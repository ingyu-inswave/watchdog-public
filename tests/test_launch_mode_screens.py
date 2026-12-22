"""방향 다섯이 화면에 서는 자리(이슈 #20611 작업 5) — 칸 아래 두 줄 설명, 옵션 줄 짧은 이름, 이슈 정보의 「방향」 칸.

브라우저 실물은 `tests/live/launch-mode.mjs` 몫이고 여기는 서버가 그린 글과 스크립트의 동작(node)을 잰다."""
import html as html_mod
import json
import re
import shutil
import subprocess

import pytest

import decision_graph
import decision_panel
import decisions
import defaults
import issues
import launchmode
import next_view
import prompt_pieces
import secretary_ledger
import sessionsteps
import settings_page
import tracker
import ui
from test_launch_mode_paths import SESSIONS, _issue, _mode, _quiet, _set, fired, post  # noqa: F401 — 픽스처

NAMES = {"probe": "조사만", "design": "설계까지", "approve": "설계 확인", "review": "머지 전 확인"}


def _fold(conn, iid):
    row = tracker.get(conn, iid)
    return issues.launch_fold("tok", row, issues.manual_launch_opts(conn, iid, row))


def _why(html):
    """설명 상자 → (칸 이름, 다섯 설명, 지금 보이는 두 줄)."""
    m = re.search(r'<div class="mode-why"([^>]*)>(.*?)</div></div>', html, re.S)
    attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', m[1]))
    shown = [html_mod.unescape(t) for t in re.findall(r"<span>(.*?)</span>", m[2])]
    return attrs["data-for"], json.loads(html_mod.unescape(attrs["data-mode-why"])), shown


# ── 칸 아래 두 줄 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("mode", defaults.SESSION_MODES)
def test_form_and_settings_explain_the_starting_direction_without_js(conn, mode):
    _set(conn, mode=mode)
    stop, out = defaults.SESSION_MODE_HELP[mode]
    for html, name in ((_fold(conn, _issue(conn)), "mode"), (settings_page.render_page("T"), "launch_mode")):
        got_name, table, shown = _why(html)
        assert got_name == name and f'<select name="{name}"' in html or f' name="{name}"' in html
        assert shown == ["멈추는 곳", stop, "나가는 것", out]
        assert table == {k: list(v) for k, v in defaults.SESSION_MODE_HELP.items()}


def test_only_the_direction_field_carries_the_box_and_both_pages_load_the_script(conn):
    page = settings_page.render_page("T")
    assert page.count('class="mode-why"') == 1 and ui.MODEWHY_JS in page
    _c, detail = issues.render_issue_detail("T", _issue(conn))
    assert detail.count('class="mode-why"') == 1 and ui.MODEWHY_JS in detail


def test_the_scripts_do_not_hold_a_second_copy_of_the_explanations():
    for stop, out in defaults.SESSION_MODE_HELP.values():
        for js in (ui.MODEWHY_JS, ui.LAUNCH_JS, ui.SETTINGS_JS):
            assert stop not in js and (out == "없음" or out not in js)


_DOM = r"""
var L = {}, box, sel, form;
function cell(){ return {textContent: ''}; }
var cells = [cell(), cell()];
sel = {value: 'review'};
form = {elements: {mode: sel}};
box = {attrs: {'data-for': 'mode', 'data-mode-why': HELP}, getAttribute: function(k){ return this.attrs[k]; },
  closest: function(){ return form; }, querySelectorAll: function(){ return cells; }};
var document = {querySelectorAll: function(){ return [box]; }, addEventListener: function(t, f){ L[t] = f; }};
var window = {addEventListener: function(t, f){ L['w:' + t] = f; }};
function setTimeout(f){ f(); }
function now(){ return cells.map(function(c){ return c.textContent; }); }
"""


def test_changing_the_field_swaps_the_two_lines():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    table = json.dumps(defaults.SESSION_MODE_HELP, ensure_ascii=False)
    js = (f"var HELP = {json.dumps(table)};" + _DOM + ui.MODEWHY_JS + r"""
var out = {first: now()};
sel.value = 'do'; L.change({target: sel}); out.changed = now();
sel.value = 'review'; L.reset({target: form}); out.reset = now();
sel.value = 'probe'; L['w:pageshow']({}); out.back = now();
sel.value = 'nope'; L.change({target: sel}); out.unknown = now();
console.log(JSON.stringify(out));""")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    want = {k: list(v) for k, v in defaults.SESSION_MODE_HELP.items()}
    assert json.loads(p.stdout) == {"first": want["review"], "changed": want["do"], "reset": want["review"],
                                    "back": want["probe"], "unknown": want["probe"]}


# ── 권한 모드 plan 의 설명 ───────────────────────────────────────────────

@pytest.mark.parametrize("mode", defaults.SESSION_MODES)
def test_the_two_lines_describe_the_lowered_direction_under_plan(conn, mode):
    _set(conn, mode=mode, perm_mode="plan")
    fold = _fold(conn, _issue(conn))
    stop, out = defaults.SESSION_MODE_HELP[launchmode.with_perm(mode, "plan")]
    assert _why(fold)[2] == ["멈추는 곳", stop, "나가는 것", out]
    assert 'data-perm="perm_mode"' in fold and f'<option value="{mode}" selected>' in fold


def test_the_settings_box_does_not_follow_a_permission_mode(conn):
    _set(conn, mode="review", perm_mode="plan")
    page = settings_page.render_page("T")
    assert _why(page)[2][1] == defaults.SESSION_MODE_HELP["review"][0]
    assert "data-perm" not in re.search(r'<div class="mode-why"[^>]*>', page)[0]


def test_picking_plan_or_a_direction_swaps_to_the_lowered_lines():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    table = json.dumps(defaults.SESSION_MODE_HELP, ensure_ascii=False)
    js = (f"var HELP = {json.dumps(table)};" + _DOM + r"""
var pm = {value: '-'}; form.elements.perm_mode = pm; box.attrs['data-perm'] = 'perm_mode';
""" + ui.MODEWHY_JS + r"""
var out = {};
pm.value = 'plan'; L.change({target: pm}); out.plan = now();
sel.value = 'probe'; L.change({target: sel}); out.probe = now();
sel.value = 'do'; L.change({target: sel}); out.do_ = now();
pm.value = 'auto'; L.change({target: pm}); out.auto = now();
console.log(JSON.stringify(out));""")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    want = {k: list(v) for k, v in defaults.SESSION_MODE_HELP.items()}
    assert json.loads(p.stdout) == {"plan": want["design"], "probe": want["probe"], "do_": want["design"], "auto": want["do"]}


def test_the_settings_field_names_the_two_lines_for_screen_readers(conn):
    page = settings_page.render_page("T")
    box = re.search(r'<div class="mode-why" id="([^"]+)"', page)[1]
    described = re.search(r'<select id="[^"]*" aria-describedby="([^"]*)" name="launch_mode"', page)[1].split()
    assert box in described and len(described) == 2
    other = re.search(r'<select id="[^"]*" aria-describedby="([^"]*)" name="launch_model"', page)[1].split()
    assert len(other) == 1


# ── 방향이 없는 이슈의 발사 폼 ───────────────────────────────────────────

_NO_MODE = [dict(tags=secretary_ledger.TAG), dict(tags=secretary_ledger.TEMP_TAG), dict(tags=tracker.COORD_TAG),
            dict(kind=tracker.CHAT_KIND)]


@pytest.mark.parametrize("kw", _NO_MODE)
def test_issues_without_a_direction_show_no_direction_anywhere(conn, kw):
    _set(conn, mode="review")
    iid = _issue(conn, **kw)
    o = issues.manual_launch_opts(conn, iid, tracker.get(conn, iid))
    words = next_view.opt_words(o, html=False).split(" · ")
    assert not [n for n in NAMES.values() if n in words]
    fold = _fold(conn, iid)
    assert 'name="mode"' not in fold.replace('<input type="hidden" name="mode"', "") and "mode-why" not in fold


@pytest.mark.parametrize("kw", [k for k in _NO_MODE if k.get("tags") != tracker.COORD_TAG])
@pytest.mark.parametrize("perm", ["-", "plan"])
def test_a_launch_without_the_direction_field_is_unchanged(conn, fired, kw, perm):
    """칸을 안 보내도 칸에 처음 서 있던 값(설정)을 보낸 것과 같은 발사문이다."""
    _set(conn, mode="review")
    conn.execute("UPDATE issue SET id=73000 WHERE id=?", (tracker.create(conn, "번호 띄우기", size="S"),))
    conn.commit()           # 번호를 키운다 — 발사문의 번호만 N 으로 바꿔 견줄 때 목록 번호와 안 겹치게
    got = []
    for extra in ({"mode": ["review"]}, {}):
        iid = _issue(conn, **kw)
        text, digest = _boxed(_fold(conn, iid))
        fired.clear()
        issues.handle_session_launch(iid, {"prompt": [text], "prompt_base": [digest], "perm_mode": [perm],
                                           "pf_force": ["1"], **extra})
        got.append((iid, fired[0][1]))
        assert _mode(conn, iid) == ""
    a, b = (text.replace(str(iid), "N") for iid, text in got)
    assert got[0][0] > 73000 and a == b


# ── 승인 카드 ────────────────────────────────────────────────────────────

YES = {"design": "이 이슈에서 이어서 만들고 원래 코드에 합친다(머지)",
       "merge": "세션이 합치고 이슈를 닫는다. push 와 배포는 저장소 설정을 따른다"}
FIX_DETAIL = tracker.APPROVE_FIX_LABEL.split(" — ")[1]
WAIT = {"design": "사람이 답할 때까지 만들지 않는다", "merge": "사람이 답할 때까지 합치지 않는다"}


def _approve_row(conn, kind):
    iid = _issue(conn, "approve" if kind == "design" else "review")
    text, bad = decisions.compose_approve(kind, bg=["목록이 두 벌로 뜨던 것을 한 벌로 고쳤다"], goal="목록을 한 벌로 만든다",
                                          see=["설계서 => /code/x"])
    assert not bad, bad
    did = launchmode.ask(conn, iid, text, kind=kind, **({} if kind == "design" else {"repo": "edge", "branch": "feat"}))
    return tracker.get_decision(conn, did)


def _plain_row(conn):
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="벽지 무늬", body="", options=[
        "줄무늬 (권장, 방이 넓어 보인다)",
        "고칠 곳을 적는다 — 다르게 고친 뒤 다시 바른다"])
    return tracker.get_decision(conn, did)


def _info_row(row):
    m = decisions.decision_model(row)
    return decisions._open_row("tok", row, m, af="", dk="", kept="")


@pytest.mark.parametrize("kind", ["design", "merge"])
def test_the_approval_card_shows_what_each_choice_leads_to(conn, kind):
    h = _info_row(_approve_row(conn, kind))
    assert "근거 보기" not in h
    assert f'<p class="why">{YES[kind]}</p>' in h and f'<p class="why">{FIX_DETAIL}</p>' in h
    assert f'<p class="why-out">{WAIT[kind]}</p>' in h and "세션이 제안을 남기지 않았다" not in h


@pytest.mark.parametrize("kind", ["design", "merge"])
def test_the_fix_choice_of_the_approval_card_leads_to_the_text_field(conn, kind):
    """둘째 보기는 답 단추가 아니라 글 칸으로 가는 링크다 — 글 없이 답이 나가지 않는다."""
    row = _approve_row(conn, kind)
    h = _info_row(row)
    did = row["id"]
    assert 'name="opt" value="1"' in h and 'name="opt" value="2"' not in h
    link = re.search(r'<a class="btn ghost" data-dfix="2"[^>]*>', h)[0]
    assert f'href="#dtext{did}"' in link and ".focus()" in link
    field = re.search(rf'<input type="text" id="dtext{did}"[^>]*>', h)[0]
    assert " required" in field                    # 빈 채로 누르면 거절 한 줄뿐인 흰 화면으로 넘어간다
    assert 'placeholder="고칠 곳"' in field and 'name="text"' in field
    assert "이 글로 답</button>" in h


def test_an_ordinary_card_keeps_its_fold_and_buttons(conn):
    row = _plain_row(conn)
    h = _info_row(row)
    assert '<details class="why"><summary>근거 보기</summary>' in h and '<p class="why">' not in h
    assert 'name="opt" value="2"' in h and "data-dfix" not in h and "dtext" not in h
    assert ('<input type="text" name="text" placeholder="선택지 밖 답" autocomplete="off" aria-label="선택지 밖 답">') in h


@pytest.mark.parametrize("kind", ["design", "merge"])
def test_the_talk_card_and_the_panel_mark_the_fix_choice(conn, kind):
    for row, marked in ((_approve_row(conn, kind), True), (_plain_row(conn), False)):
        m = decision_panel.models([row])[0]
        panel = decision_panel._block(row, m, row["issue_id"], (), False)
        talk = decision_panel._card_article("tok", row["issue_id"], row, m, cur=True, rest="")
        assert (' data-fix="2"' in panel) is marked and (' data-fix="2"' in talk) is marked


@pytest.mark.parametrize("kind", ["design", "merge"])
def test_the_session_step_view_does_not_send_the_fix_choice_without_text(conn, kind):
    row = _approve_row(conn, kind)
    st = {"state": "w", "links": [], "i": 0,
          "decision": {"id": row["id"], "title": row["title"], "body": "", "options": row["options"]}}
    h = sessionsteps._decision_body(st, {"token": "tok", "key": "k"})
    assert 'name="opt" value="1"' in h and 'name="opt" value="2"' not in h
    assert f'data-dfix="2" href="#slfix{row["id"]}"' in h and f'id="slfix{row["id"]}" name="text" placeholder="고칠 곳"' in h


# ── 옵션 줄 짧은 이름 ────────────────────────────────────────────────────

def test_option_line_names_every_direction_but_do(conn):
    for mode in defaults.SESSION_MODES:
        _set(conn, mode=mode)
        words = next_view.opt_words(issues.manual_launch_opts(conn, _issue(conn)))
        assert [n for n in NAMES.values() if n in words.split(" · ")] == ([NAMES[mode]] if mode != "do" else [])


def test_the_dialog_script_uses_the_same_short_names():
    m = re.search(r"var MODE=\{(.*?)\};", ui.LAUNCH_JS)
    assert dict(re.findall(r"(\w+):'([^']*)'", m[1])) == NAMES == defaults.SESSION_MODE_WORD


# ── 폼의 글과 「손대지 않음」 ───────────────────────────────────────────

def _boxed(fold):
    text = html_mod.unescape(re.search(r'<textarea name="prompt"[^>]*>(.*?)</textarea>', fold, re.S)[1])
    return text, re.search(r'name="prompt_base" value="([^"]*)"', fold)[1]


@pytest.mark.parametrize("start", defaults.SESSION_MODES)
def test_the_fold_holds_the_prompt_of_the_starting_direction(conn, start):
    _set(conn, mode=start)
    iid = _issue(conn)
    text, _digest = _boxed(_fold(conn, iid))
    assert text == prompt_pieces.fill_machine(issues.session_prompt(tracker.get(conn, iid), start))


def test_the_fold_holds_the_design_prompt_when_plan_lowers_it(conn):
    _set(conn, mode="review", perm_mode="plan")
    iid = _issue(conn)
    fold = _fold(conn, iid)
    assert _boxed(fold)[0] == prompt_pieces.fill_machine(issues.session_prompt(tracker.get(conn, iid), "design"))
    assert '<option value="review" selected>' in fold               # 칸은 내리기 전 방향이다


@pytest.mark.parametrize("start", defaults.SESSION_MODES)
@pytest.mark.parametrize("sent", defaults.SESSION_MODES)
@pytest.mark.parametrize("p0", ["-", "plan"])
@pytest.mark.parametrize("p1", ["-", "plan"])
def test_an_untouched_box_is_replaced_by_the_chosen_direction(conn, fired, start, sent, p0, p1):
    """p0 는 설정의 권한 모드(칸의 처음 값), p1 은 띄울 때 보낸 값이다. plan 은 발사문의 방향만 내리고 적을 방향은 고른 것이다."""
    _set(conn, mode=start, perm_mode=p0)
    iid = _issue(conn)
    row = tracker.get(conn, iid)
    text, digest = _boxed(_fold(conn, iid))
    tracker.add_log(conn, iid, "화면을 연 뒤 붙은 줄")
    issues.handle_session_launch(iid, {"prompt": [text.replace("\n", "\r\n")], "prompt_base": [digest], "mode": [sent],
                                       "perm_mode": [p1], "pf_force": ["1"]})
    got = fired[0][1]
    runs = launchmode.with_perm(sent, "" if p1 == "-" else p1)
    assert got.startswith(issues.session_prompt(row, runs)) and "화면을 연 뒤 붙은 줄" in got
    assert _mode(conn, iid) == sent
    assert ("## 멈추는 자리" in got) == (runs in launchmode.GATED)


@pytest.mark.parametrize("sent", launchmode.GATED)
def test_an_edited_box_still_gets_the_stop_section(conn, fired, sent):
    _set(conn, mode="do")
    iid = _issue(conn)
    text, digest = _boxed(_fold(conn, iid))
    issues.handle_session_launch(iid, {"prompt": ["내 말. " + text], "prompt_base": [digest], "mode": [sent], "pf_force": ["1"]})
    assert "내 말. " in fired[0][1] and "## 멈추는 자리" in fired[0][1]


# ── 이슈 정보의 「방향」 ────────────────────────────────────────────────

def _info(conn, iid):
    """편집 폼의 「방향」 칸 → (지금 값, 보기 값들), 칸이 없으면 None."""
    _c, html = issues.render_issue_detail("T", iid)
    m = re.search(r'<select name="launch_mode"[^>]*>(.*?)</select>', html, re.S)
    assert not m or ' autocomplete="off"' in m[0].split(">")[0]     # 되살린 값이 「사람이 지움」으로 읽히지 않게
    if not m:
        return None
    return re.search(r'value="([^"]*)" selected', m[1])[1], re.findall(r'<option value="([^"]*)"', m[1])


def _save(post, conn, iid, who="web", **kw):
    row = dict(tracker.get(conn, iid))
    full = {k: str(row[k] or "") for k in ("title", "body", "state", "prio", "kind", "tags", "size", "owner")}
    code, text = post(who, f"/issues/{iid}", {**full, issues.PRESET_FORM_MARK: "1", **kw})
    assert code in (200, 302), text[:300]


def test_issue_info_shows_the_recorded_direction(conn):
    assert _info(conn, _issue(conn)) == (issues.MODE_UNSET, [issues.MODE_UNSET, *defaults.SESSION_MODES])
    assert _info(conn, _issue(conn, "approve"))[0] == "approve"


@pytest.mark.parametrize("tag", [tracker.COORD_TAG, secretary_ledger.TAG])
def test_issues_without_a_direction_have_no_field(conn, tag):
    assert _info(conn, _issue(conn, tags=tag)) is None


def test_a_person_sets_and_clears_the_direction(conn, post):
    iid = _issue(conn)
    _save(post, conn, iid, launch_mode_was=issues.MODE_UNSET, launch_mode="design")
    assert _mode(conn, iid) == "design"
    _save(post, conn, iid, launch_mode_was="design", launch_mode=issues.MODE_UNSET)
    assert _mode(conn, iid) == ""


def test_an_untouched_field_never_overwrites_what_a_launch_recorded(conn, post):
    """폼을 열어 둔 사이 세션이 떠서 방향이 적혔다 — 제목만 고친 저장이 그 방향을 지우면 머지 막이가 풀린다."""
    iid = _issue(conn, "review")
    _save(post, conn, iid, title="새 제목", launch_mode_was=issues.MODE_UNSET, launch_mode=issues.MODE_UNSET)
    assert _mode(conn, iid) == "review" and tracker.get(conn, iid)["title"] == "새 제목"


def test_a_form_opened_before_the_field_existed_leaves_the_direction(conn, post):
    iid = _issue(conn, "review")
    _save(post, conn, iid, launch_model="opus")
    assert _mode(conn, iid) == "review" and tracker.get(conn, iid)["launch_model"] == "opus"


@pytest.mark.parametrize("who", SESSIONS + ["issue-launch"])
@pytest.mark.parametrize("value", ["do", "-"])
def test_calls_from_outside_the_screen_cannot_save_the_direction(conn, post, who, value):
    iid = _issue(conn, "review")
    _save(post, conn, iid, who=who, title="새 제목", launch_mode_was="review", launch_mode=value)
    assert _mode(conn, iid) == "review" and tracker.get(conn, iid)["title"] == "새 제목"


# ── 결정 그래프 ─────────────────────────────────────────────────────────

def test_the_decision_graph_drops_the_third_choice_of_an_old_team_server(conn):
    iid = _issue(conn)
    text, bad = decisions.compose_approve("design", bg=["로그인 단추를 손가락으로 누를 크기로 키우고 옆 여백을 줄인다"], goal="단추를 누르기 쉽게", see=["설계서 => /code/x"])
    assert not bad, bad
    did = launchmode.ask(conn, iid, text, kind="design")
    opts = json.loads(tracker.get_decision(conn, did)["options"])
    conn.execute("UPDATE issue_decision SET options=? WHERE id=?", (json.dumps(opts + [tracker.STATUS_QUO_LABEL]), did))
    assert decision_graph.load(conn, iid)[0]["decisions"][0]["options"] == opts
