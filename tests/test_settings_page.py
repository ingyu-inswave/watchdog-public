"""설정 화면(/settings, 이슈 #189 3항) — 표시·저장·주인 판정과의 정합."""
import json
import os
import re
import sys
import threading
from html.parser import HTMLParser

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import defaults  # noqa: E402
import findlist  # noqa: E402
import helpers  # noqa: E402
import pace  # noqa: E402
import settings_page  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
import view  # noqa: E402


MARK_GROUP = "mark"
HIDDEN = (MARK_GROUP, "driver")                      # 이 시험 콘솔(팀 밖, 구동기 하나)에 안 서는 카드


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def test_렌더_저장값_반영_및_알림_링크():
    conn = tracker.connect()
    tracker.setting_set(conn, "launch.model", "sonnet")
    conn.close()
    html = settings_page.render_page("T")
    assert '<option value="sonnet" selected>' in html
    assert 'href="/notifications"' in html
    # 알림 게이트 폼을 복제하지 않는다 — 정본은 /notifications
    assert 'name="quiet_from"' not in html


def test_서브탭과_라우트가_배선돼_있다():
    assert ("/settings", "설정") in [(p, l) for p, l, _ic
                                      in ui.SUBNAV["/infra"]]
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()
    assert 'u.path == "/settings"' in src
    assert 'u.path == "/settings/save"' in src
    assert "settings_page.handle_save(form)" in src


# ---- 이슈 #240 C3 — 레지스트리 순회 폼 ---------------------------------------

@pytest.fixture
def worker():
    """세션을 받는 다른 PC 하나 — 그때만 서는 칸(`settings_page.PC_ORDER`)이 있다."""
    import pcs
    conn = tracker.connect()
    pcs.add(conn, {"name": "w1", "ssh": "me@w1.example", "slots": 1, "jobs": "session", "session_slots": 2, "on_mode": "always", "rank": 1,
                   "only_on_power": 0, "only_on_net": "", "wd_dir": ""}, 0)
    follow(conn)
    conn.close()


@pytest.fixture(autouse=True)
def wd(monkeypatch, tmp_path):
    """다리를 놓을 PC 의 목록(`links-want.json`)이 임시 폴더에 서게."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))


def follow(conn):
    """등록 표를 저장한 콘솔이 하는 것(`pclink.wake`) — 다리를 놓을 PC 를 적는다. 다리는 안 놓는다."""
    import pclink
    pclink.follow(conn)


def test_the_pc_order_stands_only_while_another_pc_takes_sessions(monkeypatch):
    """작업자가 없으면 화면에도 찾기에도 없고, 골라 둔 값은 저장이 안 건드린다."""
    import pcs
    conn = tracker.connect()
    try:
        def seen():
            return ('name="launch_pc_order"' in settings_page.render_page("T"), settings_page.PC_ORDER in {e.at for e in findlist.SOURCES["settings"].items(conn)},
                    settings_page.PC_ORDER in settings_page.row_html(conn, settings_page.PC_ORDER))
        version = findlist.SOURCES["settings"].version(conn)
        assert seen() == (False, False, False)
        row = {"name": "w1", "ssh": "me@w1.example", "slots": 1, "jobs": "run", "session_slots": 0, "on_mode": "always", "rank": 1, "only_on_power": 0, "only_on_net": "", "wd_dir": ""}
        pcs.add(conn, row, 0)
        assert seen() == (False, False, False)
        conn.execute("UPDATE pc SET jobs='session', session_slots=2")
        conn.commit()
        follow(conn)
        assert seen() == (True, True, True) and findlist.SOURCES["settings"].version(conn) != version
        defaults.put(conn, settings_page.PC_ORDER, "rank")
        conn.execute("DELETE FROM pc")
        conn.commit()
        parsed = _Form()
        parsed.feed(settings_page.render_page("T"))
        settings_page.handle_save({**parsed.got, "token": ["T"]})
        assert defaults.get(conn, settings_page.PC_ORDER) == "rank"
    finally:
        conn.close()


def test_the_pc_order_costs_no_sql_without_another_pc_and_stands_right_after_saving(monkeypatch):
    """한 PC 구성에서는 등록 표를 안 읽는다. 「세션까지」로 저장하면 다리가 서기 앞에도, 다리를 놓는 프로세스가 아직 목록을 못 적었어도 칸이 선다."""
    import pclink
    import pcs
    conn = tracker.connect()
    row = {"name": "w1", "ssh": "me@w1.example", "slots": 1, "jobs": "session", "session_slots": 2, "on_mode": "always", "rank": 1, "only_on_power": 0, "only_on_net": "", "wd_dir": ""}
    try:
        said = []
        conn.set_trace_callback(said.append)
        assert settings_page.PC_KEYS <= settings_page.off_keys(conn) and not [q for q in said if "FROM pc" in q]
        conn.set_trace_callback(None)
        pcs.add(conn, row, 0)
        began, go = threading.Event(), threading.Event()
        monkeypatch.setattr(pclink, "_afresh", lambda *w: (began.set(), go.wait(10)))
        pclink.wake(conn)
        assert began.wait(10) and not os.path.exists(pclink.run_path(pclink.WANT)) and not settings_page.PC_KEYS & settings_page.off_keys(conn)
        go.set()
    finally:
        go.set()
        conn.close()


def test_모든_키에_입력이_있고_폼은_하나다(worker):
    import defaults
    html = settings_page.render_page("T")
    # 「화면 마킹」은 팀에 든 콘솔에만(이슈 #20442), 「구동기」는 구동기가 둘이거나 공장값이 아닐 때만 선다(이슈 #20632)
    for k in (s.key for s in defaults.SPECS if s.group not in HIDDEN + (settings_page.TERM_GROUP,)):        # 「PC 에 붙기」는 제 카드(`test_termset_view`)
        assert f'name="{defaults.form_name(k)}"' in html, k
    # 폼이 하나 — 카드별로 쪼개면 bool "항상 쓴다" 규칙이 다른 카드를 "0" 으로 덮는다
    assert html.count('action="/settings/save"') == 1


def test_잘못된_text_는_버리고_옛_값을_유지한다():
    conn = tracker.connect()
    tracker.setting_set(conn, "issue.tags", "a, b")
    conn.close()
    settings_page.handle_save(_f(token="T", issue_tags="x\ny"))
    conn = tracker.connect()
    assert tracker.setting_get(conn, "issue.tags", "") == "a, b"
    conn.close()


def test_작업_디렉토리_칸은_없다():
    """발사 자리는 등록 저장소다(이슈 #1155) — `launch.cwd` 칸은 화면에서 걷었고, DB 에 남은 옛 값은 읽지 않는다."""
    html = settings_page.render_page("T")
    assert 'name="launch_cwd"' not in html and "작업 디렉토리" not in html
    settings_page.handle_save(_f(token="T", launch_cwd="~/git/other"))
    conn = tracker.connect()
    assert tracker.setting_get(conn, "launch.cwd", "") == ""
    conn.close()


def test_launch_issue_라운드트립():
    import defaults
    code, _b, loc = settings_page.handle_save(_f(
        token="T", _form="settings", launch_model="sonnet", launch_ctx_max="50",
        launch_effort="high", launch_skip_perms="1",
        issue_prio="high", issue_size="M", issue_channel="메일",
        issue_tags="a, b"))
    assert code == 200 and re.fullmatch(r"/settings\?done=\d+", loc), loc   # 전체 폼은 쓴 칸 수를 잇는다(#20485)
    conn = tracker.connect()
    d = defaults.load(conn)
    conn.close()
    assert (d["launch.model"], d["launch.ctx_max"], d["launch.effort"],
            d["launch.skip_perms"]) == ("sonnet", 50, "high", True)
    assert (d["issue.prio"], d["issue.size"], d["issue.channel"],
            d["issue.tags"]) == ("high", "M", "메일", "a, b")
    # 안 보낸 bool 은 "0" — 라운드트립 후 렌더에 그대로 선다(달력 칸은 test_cal_settings)
    assert d["launch.notify"] is False
    html = settings_page.render_page("T")
    assert '<option value="sonnet" selected>' in html
    assert 'name="launch_skip_perms" value="1" checked>' in html
    assert 'name="issue_tags" value="a, b"' in html


# ---- 리뷰 반영 — 부분 POST 는 보낸 키만 바꾼다 --------------------------------

def _seed(**kv):
    conn = tracker.connect()
    for k, v in kv.items():
        tracker.setting_set(conn, k, v)
    conn.close()


def _vals(*keys):
    conn = tracker.connect()
    out = tuple(tracker.setting_get(conn, k, "") for k in keys)
    conn.close()
    return out


def test_부분_POST_는_보낸_키만_바꾸고_나머지는_그대로다():
    """`bin/console post /settings/save launch_model=sonnet` 가 전체 폼으로
    읽히면 안 실린 bool 이 전부 "0", text 가 "" 로 덮인다(독립 리뷰
    Important 2 — merge.auto·cal.overlay_personal·cal.work_id 가 조용히
    지워졌다). 표식(`_form=settings`)이 없으면 보낸 키만 쓴다. 달력 칸(google
    플러그인 설정)의 같은 계약은 test_cal_settings 가 잰다(판 G)."""
    _seed(**{"merge.auto": "1", "launch.skip_perms": "1",
             "issue.tags": "a, b",
             "launch.model": "opus", "launch.notify": "1"})
    code, _b, loc = settings_page.handle_save(_f(token="T", launch_model="sonnet"))
    assert (code, loc) == (200, "/settings")
    assert _vals("launch.model", "merge.auto", "launch.skip_perms",
                 "issue.tags", "launch.notify") == (
        "sonnet", "1", "1", "a, b", "1")


def test_부분_POST_의_bool_은_명시값으로만_바뀐다():
    _seed(**{"merge.auto": "1", "launch.skip_perms": "1"})
    settings_page.handle_save(_f(token="T", merge_auto="0"))
    assert _vals("merge.auto", "launch.skip_perms") == ("0", "1")
    settings_page.handle_save(_f(token="T", merge_auto="1"))
    assert _vals("merge.auto") == ("1",)
    # "1"/"0" 밖의 값은 버리고 옛 값 유지(select 밖과 같은 계약)
    settings_page.handle_save(_f(token="T", merge_auto="yes"))
    assert _vals("merge.auto") == ("1",)


def test_values_of_deleted_settings_stay_unread():
    """지운 설정의 행과 팀 사본, 담긴 공장값이 DB 에 남아 있어도 화면·저장·기동의 정리·팀 목록이 그대로 돈다."""
    import factory_basket
    import teamset
    from team_fixture import joined
    gone = {"line.on": "1", "pc.keep_for_merge": "1", "pc.batch_wait": "30"}
    _seed(**gone, **{defaults.OWN_PREFIX + "line.on": "1", "launch.model": "opus"})
    conn = tracker.connect()
    joined(conn, login="alice")
    for k, v in gone.items():
        tracker.setting_set(conn, defaults.TEAM_PREFIX + k, json.dumps({"value": v, "mode": "lock", "by": "a", "at": "t", "seq": 3}))
    tracker.setting_set(conn, factory_basket.BASKET_KEY, json.dumps([{"kind": "spec", "key": "line.on", "old": "0", "new": "1", "at": "t"}]))
    assert not set(gone) & {s.key for s in defaults.SPECS} and not set(gone) & set(teamset.rows(conn))
    assert not set(gone) & set(defaults.sweep_legacy(conn)) and factory_basket.ready(conn) == []
    conn.close()
    html = settings_page.render_page("T")
    assert "line_on" not in html and "keep_for_merge" not in html and "batch_wait" not in html
    code, _b, loc = settings_page.handle_save(_f(token="T", line_on="0", pc_batch_wait="0", launch_model="sonnet"))
    assert (code, loc) == (200, "/settings") and _vals("launch.model", "line.on") == ("sonnet", "1")
    code, _b, loc = settings_page.handle_save(_f(token="T", _form="settings", _changed="line_on,launch_model", line_on="0", launch_model="opus"))
    assert code == 200 and _vals("launch.model", "line.on") == ("opus", "1")




# ── Claude 를 안 쓰면 Claude 전용 칸은 감춘 줄이다(이슈 #20632) ──

class _Form(HTMLParser):
    """설정 저장 폼(`set-form`)이 그대로 보낼 값 — 숨긴 줄의 칸도 실린다."""

    def __init__(self):
        super().__init__()
        self.on, self.sel, self.first, self.got = False, None, None, {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.on = "set-form" in (a.get("class") or "")
        if not self.on:
            return
        if tag == "input" and a.get("name") and a.get("type") not in ("submit", "button", "file"):
            if a.get("type") != "checkbox" or "checked" in a:
                self.got[a["name"]] = [a.get("value", "")]
        elif tag == "select":
            self.sel, self.first = a.get("name"), None
        elif tag == "option" and self.sel:
            if self.first is None:
                self.first = a.get("value", "")
            if "selected" in a:
                self.got[self.sel] = [a.get("value", "")]

    def handle_endtag(self, tag):
        if tag == "select" and self.sel:
            self.got.setdefault(self.sel, [self.first])
            self.sel = None
        elif tag == "form":
            self.on = False


def _row(html, key):
    """칸 `key` 의 줄 여는 태그."""
    at = html.index(f'name="{defaults.form_name(key)}"')
    return re.findall(r'<div class="field set-row[^>]*>', html[:at])[-1]


def test_claude_keys():
    assert defaults.CLAUDE_KEYS == {
        "launch.acct_floor", "launch.limit_wake", "launch.limit_wake_batch", "launch.pace_room",
        "ask.draft_model", "ask.draft_effort", "brief.model", "brief.effort", "triage.model", "triage.effort",
        "subagent.effort_default", "subagent.effort_review", "subagent.effort_check", "subagent.effort_recipient",
        "subagent.effort_uiux", "subagent.effort_qa",
        "subagent.model_default", "subagent.model_review", "subagent.model_check", "subagent.model_recipient",
        "subagent.model_uiux", "subagent.model_qa"}


def test_claude_rows_are_hidden_and_out_of_search_without_claude(monkeypatch, tmp_path):
    helpers.fake_driver(monkeypatch, tmp_path)
    _seed(**{"driver.on": "both"})
    seen = settings_page.render_page("T")
    _seed(**{"driver.on": "api"})
    html = settings_page.render_page("T")
    for key in defaults.CLAUDE_KEYS:
        if f'name="{defaults.form_name(key)}"' not in seen:
            continue                                   # 팀 밖 콘솔에 안 서는 칸
        assert "data-at=" in _row(seen, key) and " hidden" not in _row(seen, key), key
        row = _row(html, key)
        assert " hidden" in row and "data-fk=" not in row and "data-at=" not in row and " data-fd" not in row, key
    assert "data-at=" in _row(html, "launch.effort") and " hidden" not in _row(html, "launch.effort")
    assert re.search(r'<div class="card set-sec" id="sec-g-subagent"[^>]* hidden>', html)      # 감춘 칸만 남은 카드
    assert 'data-toc="sec-g-subagent"' not in html and 'data-toc="sec-g-subagent"' in seen
    conn = tracker.connect()
    try:
        listed = {e.at for e in findlist.SOURCES["settings"].items(conn)}
        version = findlist.SOURCES["settings"].version(conn)
        defaults.put(conn, "driver.on", "both")
        both = {e.at for e in findlist.SOURCES["settings"].items(conn)}
        assert findlist.SOURCES["settings"].version(conn) != version
    finally:
        conn.close()
    assert both - listed == {k for k in defaults.CLAUDE_KEYS if k in both} and "launch.model" in listed and "brief.model" in both


def test_saving_settings_keeps_hidden_claude_values(monkeypatch, tmp_path):
    helpers.fake_driver(monkeypatch, tmp_path)
    _seed(**{"launch.limit_wake": "after_switch", "launch.limit_wake_batch": "0", "launch.model": "sonnet",
             "launch.acct_floor": "70", "subagent.model_review": "haiku", "driver.on": "api"})
    keys = sorted(defaults.CLAUDE_KEYS)
    keys.append("launch.model")
    before = _vals(*keys)
    parsed = _Form()
    parsed.feed(settings_page.render_page("T"))
    assert parsed.got["launch_model"] == ["sonnet"] and parsed.got["launch_limit_wake"] == ["after_switch"]
    code, _body, loc = settings_page.handle_save(parsed.got)
    assert code == 200 and "bad=" not in loc, loc
    assert _vals(*keys) == before


def test_전체_폼은_표식이_있어야_하고_안_실린_bool_을_0_으로_쓴다():
    _seed(**{"merge.auto": "1", "launch.skip_perms": "1"})
    settings_page.handle_save(_f(token="T", _form="settings", merge_auto="1"))
    assert _vals("merge.auto", "launch.skip_perms") == ("1", "0")


def test_부분_POST_도_잘못된_값은_버리고_옛_값을_유지한다():
    _seed(**{"launch.model": "sonnet", "issue.tags": "a, b"})
    settings_page.handle_save(_f(token="T", launch_model="gpt-9",
                                 issue_tags="x\ny"))
    assert _vals("launch.model", "issue.tags") == ("sonnet", "a, b")


def test_렌더된_폼에_표식이_실린다():
    html = settings_page.render_page("T")
    assert '<input type="hidden" name="_form" value="settings">' in html
    # 폼 안에 있어야 한다(폼 밖이면 제출에 안 실린다)
    i = html.index('action="/settings/save"')
    j = html.index("</form>", i)
    assert 'name="_form" value="settings"' in html[i:j]


def test_field_labels_are_wired_to_their_controls(worker):
    """라벨·설명이 컨트롤에 **실제로 이어져 있다**(이슈 #395 I1, 독립 리뷰 I4).

    `_field` 가 `<label>` 로 컨트롤을 감싸던 구조를 버리고 `for`/`id` 배선으로
    갈았는데, 그 배선을 깨도 우는 것이 아무것도 없었다 — `for="{fid}-oops"` 로
    어긋내도 pytest 13건과 라이브 그물 10건이 전부 초록이었다(리뷰 실측).
    렌더 그물(`tests/live/layout.mjs` [7])은 *글줄의 y 띠*만 재므로 라벨 연결에
    눈이 없다. 여긴 문자열로 충분한 자리다 — id 는 렌더 결과가 아니다.

    칸 수도 함께 센다. 구조가 인라인으로 되돌아가면 `label[for=]` 가 0개가
    되는데, 0개짜리 배선은 **전부 옳다**고 통과한다(같은 실패 모양을
    layout.mjs [7]·[8]이 이미 겪었다)."""
    html = settings_page.render_page("T")
    i = html.index('action="/settings/save"')
    form = html[i:html.index("</form>", i)]
    live = settings_page.LIVE_GROUP
    desk = html[html.index('id="sec-desk"'):html.index('id="sec-g-view"')]          # 「데스크톱 창」 카드(이슈 #20433)
    # 저장 폼과 폼 밖 「보기」 카드(이슈 #20317) — 둘 다 같은 배선이다
    for part, shown in ((form, [s for s in defaults.SPECS if s.group not in settings_page.LIVE_GROUPS and s.group not in HIDDEN]),
                        (desk, [s for s in defaults.SPECS if s.group == settings_page.DESK_GROUP]),
                        (_view_card(html), [s for s in defaults.SPECS if s.group == live])):
        fors = re.findall(r'<label class="flabel" for="([^"]+)"', part)
        ids = re.findall(r'\sid="([^"]+)"', part)
        n_spec = len(shown)

        # 스펙 하나가 칸 하나 — bool 도 첫 칸의 이름이 `for` 로 잇는다(이슈 #2310)
        assert len(fors) == n_spec > 0, f"라벨 배선 {len(fors)}칸"
        assert len(ids) == len(set(ids)), "중복 id"
        for f in fors:
            assert f'id="{f}"' in part, f"끊긴 for: {f}"

        # 설명은 aria-describedby 로 따로 잇는다(이름은 라벨 몫)
        for d in " ".join(re.findall(r'aria-describedby="([^"]+)"', part)).split():     # 칸 하나가 설명 둘을 가리킬 수 있다
            assert f'id="{d}"' in part, f"끊긴 describedby: {d}"
        n_help = sum(1 for s in shown if s.help)
        assert part.count("aria-describedby=") == n_help > 0


# ---- 이슈 #20317 작업 5 — 「보기」 카드(판단 14·27·37, 18절) ----------------------

def _view_card(html):
    i = html.index('id="sec-g-view"')
    return html[i:html.index('<form class="set-form"', i)]


def test_view_card_present_and_no_save_button():
    """카드 하나에 드롭다운 다섯, 저장 단추가 없다 — 고르면 바로 건다(판단 14·27). 저장 폼 밖이라 전체 폼 제출에 안 실린다."""
    html = settings_page.render_page("T")
    card = _view_card(html)
    assert html.index('id="sec-g-view"') < html.index('<form class="set-form"'), "보기 카드는 저장 폼 밖(앞)이다"
    assert ui.icon("tune") in card and ">보기<" in card.replace(f"{ui.icon('tune')} ", ">")
    for k in view.KEYS:
        assert re.search(rf'<select [^>]*data-view-key="{re.escape(k)}"', card), k
    assert card.count("<select ") == len(view.KEYS) == 5
    for lb in ("글자 크기 — 데스크톱<", "글자 크기 — 폰<", "테마<"):
        assert lb in card, lb
    assert 'type="submit"' not in card and "저장</button>" not in card
    assert "data-fresh-ignore" in card                    # 고른 칸이 화면을 「쓰는 중」으로 굳히지 않게
    # 옵션 글은 %·테마 이름이다(단위는 %만, 판단 37)
    assert '<option value="14" selected>100%</option>' in card and not re.search(r"<option [^>]*>[^<]*px", card)
    assert '>터미널 어두움</option>' in card
    # 절 목록 — 내 메뉴 바로 뒤, 화면·동작 앞(화면 차례)
    jump = html[html.index('data-set-toc'):]
    assert jump.index('href="#sec-menu"') < jump.index('href="#sec-g-view"') < jump.index('href="#sec-g-ui"')


def test_view_card_says_size_reaches_every_screen():
    """판 2(글자 크기 전역) — 데스크톱 크기 설명은 판 1 의 「대화 면 글자에만」이 아니라 시안 글이다(본문·행 높이, 틀은 그대로)."""
    card = _view_card(settings_page.render_page("T"))
    assert "본문 글자와 목록 행 높이. 메뉴·머리 줄·하단 탭·작성 줄은 그대로다. 폰이 아닌 창이 이 값을 쓴다" in card
    assert "같은 뜻. 터치 폰(폭 1179px 이하)이 이 값을 쓴다" in card
    assert "대화 면 글자에만" not in card


def test_view_card_selected_values():
    import people
    conn = tracker.connect()
    people.pref_set(conn, "view.fz_phone", None, "18")
    people.pref_set(conn, "view.theme", None, "term-hc")
    conn.close()
    card = _view_card(settings_page.render_page("T"))
    phone = card[card.index('data-view-key="view.fz_phone"'):]
    phone = phone[:phone.index("</select>")]
    assert '<option value="18" selected>129%</option>' in phone
    assert '<option value="term-hc" selected>' in card
    desk = card[card.index('data-view-key="view.fz_desk"'):]
    assert '<option value="14" selected>100%</option>' in desk[:desk.index("</select>")]


def test_full_form_save_leaves_view_keys():
    """다른 카드의 전체 폼 저장은 보기 세 칸을 안 쓴다 — 다른 기기에서 바뀐 값을 덮지 않고(18절 「한 번에 한 키」), 행이 없는
    키에 공장값 행을 만들어 옛 값 옮기기(판단 25)를 막지도 않는다. 보기 칸 이름이 실려 와도(손으로 만든 전체 폼) 안 쓴다."""
    _seed(**{"view.theme": "term-dark"})
    code, _b, loc = settings_page.handle_save(_f(token="T", _form="settings", launch_model="sonnet"))
    assert code == 200 and re.fullmatch(r"/settings\?done=\d+", loc), loc   # 전체 폼은 쓴 칸 수를 잇는다(#20485)
    conn = tracker.connect()
    rows = {k for (k,) in conn.execute("SELECT key FROM setting WHERE key LIKE 'view.%'")}
    conn.close()
    assert rows == {"view.theme"}, "전체 폼이 보기 키 행을 만들었다"
    assert _vals("view.theme", "launch.model") == ("term-dark", "sonnet")
    settings_page.handle_save(_f(token="T", _form="settings", view_theme="term-hc", view_fz_desk="18"))
    assert _vals("view.theme", "view.fz_desk") == ("term-dark", "")
    settings_page.handle_save(_f(token="T", _form="settings", _changed="view_theme", view_theme="term-hc"))
    assert _vals("view.theme") == ("term-dark",)


def test_partial_post_view_key():
    """기기 스크립트(`wdView`)의 길 — 표식 없는 부분 POST 는 보낸 키만 쓰고, 보기 밖 값은 버린다(`defaults.accepts`)."""
    _seed(**{"view.theme": "default", "view.fz_desk": "14"})
    code, _b, loc = settings_page.handle_save(_f(token="T", view_theme="term-hc"))
    assert (code, loc) == (200, "/settings")
    assert _vals("view.theme", "view.fz_desk") == ("term-hc", "14")
    settings_page.handle_save(_f(token="T", view_theme="x"))
    settings_page.handle_save(_f(token="T", view_fz_phone="15"))
    assert _vals("view.theme", "view.fz_phone") == ("term-hc", "")


def test_live_marker_success_is_204():
    """기기 스크립트의 바로 남기기(표식 `_live=1`)는 남으면 빈 204 다 — 302·200 은 성공으로 읽지 않는다(로그인 만료 302,
    DB 오류 200 「저장 실패」를 가른다)."""
    _seed(**{"view.theme": "default"})
    m = dict([settings_page.LIVE_MARKER])
    code, body, loc = settings_page.handle_save(_f(token="T", view_theme="term-hc", **m))
    assert (code, body, loc) == (204, "", "")
    assert _vals("view.theme") == ("term-hc",)


def test_live_marker_refused_value_is_400():
    """표식이 있으면 받지 못한 값도 성공으로 답하지 않는다 — 기기에 실패로 남아 다시 남긴다."""
    m = dict([settings_page.LIVE_MARKER])
    code, _b, loc = settings_page.handle_save(_f(token="T", view_theme="x", **m))
    assert (code, loc) == (400, "")


def test_live_marker_db_error_is_5xx(monkeypatch):
    import sqlite3

    def boom():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)
    m = dict([settings_page.LIVE_MARKER])
    code, _b, loc = settings_page.handle_save(_f(token="T", view_theme="term-hc", **m))
    assert code >= 500 and loc == ""
    code, _b, loc = settings_page.handle_save(_f(token="T", view_theme="term-hc"))
    assert (code, loc) == (200, ""), "표식이 없으면 옛 계약 그대로(200 「저장 실패」)"


def test_no_live_marker_keeps_302_contract():
    """표식이 없는 부분 POST(`repo.pick_advance` 끄개)와 전체 폼은 옛 계약 그대로 — 남으면 `/settings` 로 302."""
    code, _b, loc = settings_page.handle_save(_f(token="T", repo_pick_advance="0"))
    assert (code, loc) == (200, "/settings")
    assert _vals("repo.pick_advance") == ("0",)


_CARD_H = r"""
var dcl = [], calls = [], subs = [], offs = 0, state = {theme: 'term-hc', fz_desk: 18, fz_phone: 14};
function Sel(k, v){ this.k = k; this.value = v; this.L = {};
  this.getAttribute = function(a){ return a === 'data-view-key' ? this.k : null; };
  this.dispatchEvent = function(e){ kept.push(this.k); return true; };
  this.L.change = function(){ onChange({target: this}); }.bind(this); }
var onChange = null, kept = [], sels = [new Sel('view.fz_desk', '14'), new Sel('view.fz_phone', '14'), new Sel('view.theme', 'default')];
var card = {isConnected: true, querySelectorAll: function(){ return sels; }, addEventListener: function(t, f){ if (t === 'change') onChange = f; }};
var doc = {getElementById: function(id){ return id === 'sec-g-view' ? card : null; },
           addEventListener: function(t, f){ if (t === 'DOMContentLoaded') dcl.push(f); }};
var win = {};
var fake = {setKey: function(k, v){ calls.push([k, v]); },
            on: function(f){ subs.push(f); return function(){ offs++; }; },
            get: function(){ return state; }};
function vals(){ return sels.map(function(s){ return s.value; }); }
"""


def test_view_card_script_wires_selects_to_wdview():
    """고르면 `wdView.setKey(키, 값)` 로 바로 건다. 다른 입구·창에서 바뀌면(`wdView.on`) 칸을 맞춘다. 셸 번들은 본문 뒤라 문서가 다
    실린 뒤에 잇는다. 카드가 문서에서 빠지면 듣개를 뗀다."""
    from test_sessionchat_js import _node
    html = settings_page.render_page("T")
    assert f"<script>{settings_page.VIEW_CARD_JS}</script>" in _view_card(html)
    js = (f"var SRC = {json.dumps(settings_page.VIEW_CARD_JS)};" + _CARD_H + """
new Function('window', 'document', SRC)(win, doc);
var before = vals(), early = subs.length;
win.wdView = fake; dcl.forEach(function(f){ f(); });
var loaded = vals();
sels[2].value = 'term-amber'; sels[2].L.change();
sels[1].value = '20'; sels[1].L.change();
subs[0]({theme: 'term-dark', fz_desk: 22, fz_phone: 20});
var synced = vals();
card.isConnected = false; subs[0](state);
console.log(JSON.stringify({before: before, early: early, loaded: loaded, calls: calls, synced: synced, subs: subs.length, offs: offs}));
""")
    r = _node(js)
    assert r["before"] == ["14", "14", "default"] and r["early"] == 0
    assert r["loaded"] == ["18", "14", "term-hc"]                    # 기기에 남은 값(wdView.get)으로 맞춘다
    assert r["calls"] == [["view.theme", "term-amber"], ["view.fz_phone", "20"]]
    assert r["synced"] == ["22", "20", "term-dark"] and r["subs"] == 1 and r["offs"] == 1


# ---- 이슈 #20442 작업 6 — 설정 카드 「화면 마킹」(판단 33~35) ---------------------------

def _mark_card(html):
    i = html.index('id="sec-g-mark"')
    return html[i:html.index("</form>", i)]


def _join(login, keeper="", **settings):
    import json
    from team_fixture import joined
    conn = tracker.connect()
    joined(conn, login=login)
    if keeper:
        tracker.setting_set(conn, "team.srv.team.console_keeper", keeper)
        conn.execute("INSERT INTO team_person(login, disabled, updated) VALUES(?, 0, '2026-12-05T10:00:00')", (keeper,))
        conn.commit()
    for k, v in settings.items():
        tracker.setting_set(conn, k.replace("_", ".", 1), v)
    conn.close()


def test_mark_card_by_console():
    """팀 밖에는 카드가 없고, 팀원에게는 앞 둘, 담당자에게는 뒤 하나만 선다(판단 33). 「내 인박스에 담는다」면 뒤 칸이 감춰진다."""
    assert 'id="sec-g-mark"' not in settings_page.render_page("T") and 'name="mark_' not in settings_page.render_page("T")
    _join("alice", keeper="bob")                                       # 팀원 — 담당자는 bob
    html = settings_page.render_page("T")
    card = _mark_card(html)
    assert html.index('id="sec-g-mark"') > html.index('action="/settings/save"')       # 저장 폼 안이다
    assert 'name="mark_to"' in card and 'name="mark_quiet"' in card and 'name="mark_portal"' not in card
    assert "mark_to:['keeper','mark_quiet']" in ui.SETTINGS_JS
    assert "담당자는 bob 이다" in card and 'data-set="mark_quiet"' in card and 'data-set="mark_quiet" hidden' not in card
    assert re.search(r'<option value="keeper" selected>', card)
    tracker_conn = tracker.connect()
    tracker.setting_set(tracker_conn, "mark.to", "inbox")
    tracker_conn.close()
    card = _mark_card(settings_page.render_page("T"))
    assert re.search(r'data-set="mark_quiet" hidden', card)              # 인박스면 「저절로 보내기까지」는 쓸 일이 없다
    conn = tracker.connect()                                             # 담당자 — 담당자 자신의 콘솔
    tracker.setting_set(conn, "team.login", "bob")
    tracker.setting_set(conn, "team.srv.team.console_keeper", "bob")
    conn.close()
    card = _mark_card(settings_page.render_page("T"))
    assert 'name="mark_portal"' in card and 'name="mark_to"' not in card and 'name="mark_quiet"' not in card
    assert '<option value="10" selected>' in card and "끔" in card


def test_mark_card_without_a_keeper_says_so():
    _join("alice")                                                       # 팀에 들었으나 담당자가 없다
    card = _mark_card(settings_page.render_page("T"))
    assert "지금은 담당자가 없다. 정해질 때까지 내 인박스에 담긴다" in card and 'name="mark_to"' in card


def test_saving_keeps_the_hidden_marks_settings():
    """보이지 않는 칸은 폼에 안 실리고, 저장이 그 값을 바꾸지 않는다 — 담당자 콘솔은 앞 둘을, 팀원 콘솔은 뒤 하나를 지킨다."""
    _join("alice", keeper="bob")
    _seed(**{"mark.to": "inbox", "mark.quiet": "12", "mark.portal": "30"})
    code, _body, _loc = settings_page.handle_save(_f(_form="settings", launch_model="sonnet", mark_to="keeper"))
    assert code == 200 and _vals("mark.to", "mark.quiet", "mark.portal") == ("keeper", "12", "30")
    code, _body, _loc = settings_page.handle_save(_f(_form="settings", _changed="mark_quiet", mark_quiet="7"))
    assert _vals("mark.to", "mark.quiet", "mark.portal") == ("keeper", "7", "30")
    conn = tracker.connect()
    tracker.setting_set(conn, "team.login", "bob")
    conn.close()
    settings_page.handle_save(_f(_form="settings", _changed="mark_portal", mark_portal="60"))
    assert _vals("mark.to", "mark.quiet", "mark.portal") == ("keeper", "7", "60")


def test_mark_card_says_why_the_portal_failed():
    """저절로 가져오기가 안 되면 그 줄에 시각, 까닭, 마크가 안 사라진다는 말이 빨갛게 선다(판단 35). 끄면 서지 않는다."""
    import json
    import teammarks
    _join("bob", keeper="bob")                                           # 내가 담당자
    card = _mark_card(settings_page.render_page("T"))
    assert 'role="alert"' not in card
    conn = tracker.connect()
    tracker.setting_set(conn, teammarks.AUTO_KEY, json.dumps({"fail_at": "2026-12-15T16:50:03", "why": "no_token"}))
    conn.close()
    card = _mark_card(settings_page.render_page("T"))
    err = card[card.index('role="alert"') - 40:]
    assert "12-15 16:50" in err and ui.esc(teammarks.REASONS["no_token"]) in err
    assert "팀 포털에 남아 있고" in err
    _seed(**{"mark.portal": "0"})
    assert 'role="alert"' not in _mark_card(settings_page.render_page("T"))


def test_mark_card_shows_a_rejected_quiet_value():
    """「화면 마킹」 카드도 다른 카드처럼 저장이 거절한 값(`bad`)을 받는다 — 그 칸 옆에 까닭 줄과 `set-bad` 가 선다."""
    _join("alice", keeper="bob")
    card = _mark_card(settings_page.render_page("T", bad={"mark_quiet": "99"}))
    assert "set-row set-bad" in card and 'value="99"' in card
    assert 'role="alert"' in card or "set-err" in card


def test_view_card_theme_pick_is_recorded_as_a_pick_other_keys_are_not():
    """테마 칸은 사람이 고른 날을 적는 `wdView.pickTheme` 로 건다(이슈 #20279 판단 75). 크기 칸은 그대로 `setKey`, `pickTheme` 이 없는
    옛 기기 스크립트면 테마도 `setKey` 로 건다."""
    from test_sessionchat_js import _node
    js = (f"var SRC = {json.dumps(settings_page.VIEW_CARD_JS)};" + _CARD_H + """
fake.pickTheme = function(v){ calls.push(['pick', v]); };
win.wdView = fake;
new Function('window', 'document', SRC)(win, doc);
dcl.forEach(function(f){ f(); });
sels[2].value = 'term-amber'; sels[2].L.change();
sels[0].value = '20'; sels[0].L.change();
delete fake.pickTheme;
sels[2].value = 'term-dark'; sels[2].L.change();
console.log(JSON.stringify(calls));
""")
    assert _node(js) == [["pick", "term-amber"], ["view.fz_desk", "20"], ["view.theme", "term-dark"]]


def test_view_card_survives_row_swap_and_tells_when_a_value_was_kept():
    """팀 값을 걸거나 풀면 칸 줄이 통째로 갈린다(이슈 #20575) — 새 select 로 골라도 걸린다. 다 남았을 때만 `wd:kept` 로 알리고, 보내는
    중이거나 못 남겼으면 알리지 않는다. 다른 자리(보기 설정 판)에서 고른 값도 알린다."""
    from test_sessionchat_js import _node
    js = (f"var SRC = {json.dumps(settings_page.VIEW_CARD_JS)};" + _CARD_H + """
var log = [];
function st(o){ return Object.assign({theme: 'default', fz_desk: 14, fz_phone: 14, busy: false, pending: false}, o); }
state = st({});
win.wdView = fake; win.CustomEvent = global.CustomEvent = function(){};
new Function('window', 'document', SRC)(win, doc);
log.push(kept.length);
sels[2] = new Sel('view.theme', 'default');
sels[2].value = 'term-dark'; sels[2].L.change();
subs[0](st({theme: 'term-dark', busy: true})); log.push(kept.length);
subs[0](st({theme: 'term-dark'})); log.push(kept.join());
subs[0](st({theme: 'term-dark'})); log.push(kept.length);
subs[0](st({theme: 'term-hc', pending: true})); log.push(kept.length);
subs[0](st({theme: 'term-hc'})); log.push(kept.length);
console.log(JSON.stringify({calls: calls, log: log}));
""")
    r = _node(js)
    assert r["calls"] == [["view.theme", "term-dark"]]
    assert r["log"] == [0, 0, "view.theme", 1, 1, 2]


# ── 찾기(이슈 #20485 6-1) ──────────────────────────────────────────────────────

def test_find_bar_menu_and_toc_replace_jump_chips():
    html = settings_page.render_page("t", q="모델", c=True, at="launch.model")
    assert 'data-set-root data-at="launch.model" data-c="1"' in html
    assert 'placeholder="설정 필터"' in html and 'aria-label="설정 이름·설명·키 필터"' in html
    assert 'data-fkey="c"' in html and 'data-fkey="toc"' in html and 'value="모델"' in html
    assert 'class="set-jump"' not in html and 'data-set-toc' in html
    assert '<a href="#sec-g-launch" data-toc="sec-g-launch"><span>세션 발사 기본값</span>' in html
    assert 'data-pact="toc" hidden' in html


def test_rows_carry_match_fields_and_factory_line():
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "launch.model", "sonnet")
    finally:
        conn.close()
    html = settings_page.render_page("t")
    row = re.search(r'<div class="field set-row"[^>]*data-at="launch\.model"[^>]*>', html).group(0)
    assert 'data-fk="launch model"' in row and "data-fd" in row and 'data-fo="' in row
    assert "공장값 opus(기본)" in html


def test_live_cards_have_tag_and_search_card_counts():
    html = settings_page.render_page("t")
    for cid in ("sec-desk", "sec-g-view", "sec-merge", "sec-pc"):
        head = html[html.index(f'id="{cid}"'):][:600]
        assert "바로 걸림" in head, cid
    card = html[html.index('id="sec-g-search"'):][:3000]
    assert "이미 검색 창에 있다" in card and re.search(r'<span class="set-cnt">[\d,]+건</span>', card)


def test_save_redirect_keeps_q_and_c():
    code, _body, loc = settings_page.handle_save({"token": ["t"], "_form": ["settings"], "_changed": ["launch_model"],
                                                 "launch_model": ["sonnet"], "_fq": ["모델"], "_fc": ["1"]})
    assert code == 200 and loc == "/settings?q=%EB%AA%A8%EB%8D%B8&c=1&done=1"


def test_save_redirect_without_find_and_partial_post():
    _c, _b, loc = settings_page.handle_save({"_form": ["settings"], "_changed": ["launch_model"], "launch_model": ["sonnet"]})
    assert loc == "/settings?done=1"
    _c, _b, loc = settings_page.handle_save({"launch_model": ["sonnet"], "_fq": ["x"]})     # 부분 POST 는 그대로
    assert loc == "/settings"


def test_rejected_save_keeps_q_and_c_before_bad():
    ints = [s for s in defaults.SPECS if defaults.spec_bounds(s) and s.scope != "person" and s.group not in settings_page.LIVE_GROUPS]
    s = ints[0]
    name = defaults.form_name(s.key)
    _c, _b, loc = settings_page.handle_save({"_form": ["settings"], "_changed": [name], name: ["99999999"],
                                            "_fq": ["글"], "_fc": ["1"]})
    assert loc.startswith(f"/settings?q=%EA%B8%80&c=1&bad={name}&v_{name}=99999999") and loc.endswith(f"#set-{name}"), loc


def test_hidden_find_fields_in_form_and_done_note():
    html = settings_page.render_page("t", done=3)
    assert 'name="_fq"' in html and 'name="_fc"' in html
    assert '<p class="set-done" role="status">저장했다 3건</p>' in html
    assert 'class="set-done"' not in settings_page.render_page("t")


def test_item_total_matches_findlist_settings_source():
    """찾기 줄의 전체 수(`data-wd-total-all`)는 검색 창 설정 원천의 항목 수와 같다 — 판단 47(원천 머리 수 = 화면 수)."""
    import findlist
    conn = tracker.connect()
    try:
        n = len(findlist.SOURCES["settings"].items(conn))
    finally:
        conn.close()
    html = settings_page.render_page("t")
    assert f'data-wd-total-all="{n}"' in html


def test_outside_cards_are_items_and_factory_chip_count():
    html = settings_page.render_page("t")
    for cid in ("sec-menu", "sec-links", "sec-connect", "sec-merge", "relay-card", "sec-pc", "sec-stage", "sec-notify", "sec-keys"):
        card = html[html.index(f'id="{cid}"'):][:700]
        assert f'data-card="' in card and " data-item " in card and f'data-at="{cid}"' in card and 'class="set-hn" hidden' in card, cid
    assert '<p class="set-was" data-live hidden></p>' in html and '<p class="set-was" hidden></p>' in html   # 바로 걸리는 칸과 저장 칸
    # 공장값과 다른 칸이 없으면 메뉴 항목 수는 0
    assert re.search(r'data-fkey="c"[^>]*>.*?<span class="fmi-n">0</span>', html)


def test_partial_post_with_bad_value_keeps_bad_redirect():
    """부분 POST(표식 없음)도 거절하면 `bad`·`v_` 주소로 돌아온다 — 찾기 상태가 없을 뿐 옛 길 그대로다(이슈 #20252)."""
    s = [s for s in defaults.SPECS if defaults.spec_bounds(s) and s.scope != "person" and s.group not in settings_page.LIVE_GROUPS][0]
    name = defaults.form_name(s.key)
    _c, _b, loc = settings_page.handle_save({name: ["99999999"]})
    assert loc == f"/settings?bad={name}&v_{name}=99999999#set-{name}", loc


def test_group_titles_follow_new_groups(monkeypatch):
    """칸마다 제목 표를 새로 짓지 않되(캐시), 플러그인이 그룹을 더하면(`GROUPS` 가 새 튜플) 따라간다."""
    a = settings_page._group_titles()
    assert a is settings_page._group_titles() and a["ui"]
    monkeypatch.setattr(defaults, "GROUPS", defaults.GROUPS + (("zz", "새 그룹"),))
    assert settings_page._group_titles()["zz"] == "새 그룹"


def test_console_done_param_is_capped():
    """`done` 는 여섯 자리까지만 읽는다 — 아주 긴 수(`int` 한도 밖)가 화면을 「설정 조회 실패」로 만들지 않는다."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()
    assert 'int(q["done"][0][:6]) if (q.get("done") or [""])[0][:6].isdecimal()' in src
    assert int(("9" * 5000)[:6]) == 999999 and "저장했다 999,999건" in settings_page.render_page("t", done=999999)


def test_pace_rows_sit_under_the_caps_and_show_the_level_now(conn):
    """판단 24·26 — 두 상한 밑·계정 여유 기준 위, 두 상한 밑에 지금 걸린 수, 단계 밑에 지금 단계와 사용량 화면 링크."""
    page = settings_page.render_page("T")
    at = [page.index(f'data-set="{n}"') for n in ("launch_spawn_cap", "launch_queue_cap", "launch_pace", "launch_queue_low", "launch_queue_high",
                                                  "launch_spawn_low", "launch_spawn_high", "launch_high_open", "launch_pace_room", "launch_acct_floor")]
    assert at == sorted(at)
    assert "처리량 단계로 지금 2개" in page and "처리량 단계로 지금 3개" in page      # 공장값 — 자동·이력 없음은 보통(기준 2·3)
    assert "지금 보통(자동)" in page and "/usage#pace" in page


def test_level_number_rows_say_what_really_runs(conn):
    """단계마다의 수 칸 밑 한 줄(이슈 #20610) — 실제로 도는 수, 고른 수가 보통과 어긋나면 그 까닭, 끈 대기열이면 끔."""
    page = settings_page.render_page("T")
    assert "낮음이면 2개 — 안 정해서 동시 상한의 절반(올림)이다" in page and "높음이면 6개 — 안 정해서 동시 상한의 두 배(6까지)다" in page
    assert "높음이면 4개 — 안 정해서" in page                                                              # 기준 3·2 의 오늘 셈
    settings_page.handle_save({"launch_queue_high": ["24"], "launch_spawn_high": ["1"], "launch_queue_low": ["8"]})
    page = settings_page.render_page("T")
    assert "높음이면 24개</div>" in page and pace.current(conn, 0).caps("high") == (24, 2)
    assert "높음이면 2개 — 고른 1개가 보통(2개)보다 작아서 보통 값으로 돈다" in page
    assert "낮음이면 3개 — 고른 8개가 보통(3개)보다 커서 보통 값으로 돈다" in page
    tracker.setting_set(conn, "launch.queue_cap", "0")
    assert "높음이면 0개 — 동시 상한이 0(끔)이다" in settings_page.render_page("T")


def test_open_high_says_unlimited_and_why_it_is_held(conn, monkeypatch):
    """무제한을 고르면 칸 밑 줄이 「무제한」이고, 메모리가 모자라면 정한 수로 돈다고 말한다(이슈 #20610)."""
    monkeypatch.setattr(pace, "mem_tight", lambda: False)
    settings_page.handle_save({"launch_high_open": ["queue"], "launch_pace": ["high"]})
    page = settings_page.render_page("T")
    assert "높음이면 무제한 — 아래 「높음일 때 수 제한」에서 풀었다" in page and "처리량 단계로 지금 무제한" in page
    assert "1000000개" not in page and "무제한을 골랐지만" not in page
    monkeypatch.setattr(pace, "mem_tight", lambda: True)
    page = settings_page.render_page("T")
    assert "무제한을 골랐지만 지금은 이 PC 의 메모리가 모자라 높음이어도 정한 수로 돈다" in page and "높음이면 6개" in page


def test_saving_the_pace_in_settings_leaves_a_hand_line(conn, monkeypatch):
    monkeypatch.setattr(pace, "verdict", lambda now=None: pace.Verdict("none"))
    settings_page.handle_save({"launch_pace": ["low"]})
    assert [(x.by, x.frm_set, x.to_set, x.why) for x in pace.read_changes()] == [("hand", "auto", "low", pace.SETTINGS_WHY)]
    settings_page.handle_save({"launch_pace": ["low"]})
    assert len(pace.read_changes()) == 1                                     # 같은 값은 줄을 안 남긴다(D6)
    assert "지금 낮음(손)" in settings_page.render_page("T")


# ── 「구동기」 카드(이슈 #20632) — 구동기가 하나이고 공장값이면 화면에도 찾기에도 없다 ────────

def _driver_card():
    conn = tracker.connect()
    try:
        listed = {e.at for e in findlist.SOURCES["settings"].items(conn)}
        version = findlist.SOURCES["settings"].version(conn)
    finally:
        conn.close()
    html = settings_page.render_page("T")
    shown = 'id="sec-g-driver"' in html
    assert shown == ('name="driver_on"' in html) == ("driver.on" in html)
    assert shown == ("driver.on" in listed) == ("driver.default" in listed) == ("driver.role.impl" in listed)
    return shown, version


def test_driver_card_visibility(monkeypatch, tmp_path):
    shown, factory = _driver_card()
    assert not shown
    _seed(**{"driver.on": "claude", "driver.default": "claude"})
    assert _driver_card() == (False, factory)
    _seed(**{"driver.on": "both"})                      # 하나만 실려도 공장값이 아니면 선다 — 되돌릴 자리
    shown, changed = _driver_card()
    assert shown and changed != factory
    _seed(**{"driver.on": "claude"})
    helpers.fake_driver(monkeypatch, tmp_path)           # 둘이 실리면 공장값이어도 선다
    assert _driver_card()[0]


def test_the_context_line_speaks_of_api_sessions_only_where_they_run(monkeypatch, tmp_path):
    """API 세션의 % 는 그 모델의 맥락 크기로 센다(이슈 #20643). 안 쓰는 관제소에서는 도움말이 정한 글 그대로다."""
    plain = settings_page.render_page("T")
    assert defaults.spec("launch.ctx_max").help + "</div>" in plain and settings_page.API_CTX_NOTE not in plain
    for on in ("both", "api"):
        _seed(**{"driver.on": on})
        assert settings_page.render_page("T").count(defaults.spec("launch.ctx_max").help + settings_page.API_CTX_NOTE) == 1
    _seed(**{"driver.on": "claude"})
    helpers.fake_driver(monkeypatch, tmp_path)           # 실려 있어도 켜지 않았으면 그대로다
    assert settings_page.API_CTX_NOTE not in settings_page.render_page("T")


# ---- 모델과 effort 칸의 보기(이슈 #20644) ------------------------------------

def _select_of(html, key):
    """칸 `key` 의 고르기 `(여는 태그, [(값, 글)], 고른 값)`."""
    tag, body = re.search(rf'(<select [^>]*name="{defaults.form_name(key)}"[^>]*>)(.*?)</select>', html, re.S).groups()
    opts = re.findall(r'<option value="([^"]*)"( selected)?>([^<]*)</option>', body)
    return tag, [(v, label) for v, _on, label in opts], [v for v, on, _label in opts if on]


def test_session_model_fields_show_the_drivers_that_are_on(monkeypatch, tmp_path):
    helpers.fake_driver(monkeypatch, tmp_path)
    _seed(**{"driver.on": "both"})
    html = settings_page.render_page("T")
    assert [v for v, _t in _select_of(html, "launch.model")[1]] == ["-", "opus", "sonnet", "fable", "fake-small", "fake-big"]      # 구동기 묶음 — 「-」 가 묶음 밖 맨 앞
    assert "fake big" in _row(html, "once.plan_model") and "fake big" not in _row(html, "here.model")      # 화면 안 찾기 글
    _seed(**{"driver.on": "api"})
    html = settings_page.render_page("T")
    _tag, opts, on = _select_of(html, "launch.model")
    assert opts == [("-", "기본 모델"), ("fake-small", "fake-small"), ("fake-big", "fake-big"), ("opus", "opus(기본)")]
    assert on == ["opus"]                              # 지금 값이 목록 밖이어도 그 값으로 선다
    assert " hidden" not in _row(html, "launch.model")


def test_stored_api_model_without_its_plugin_is_not_overwritten(monkeypatch, tmp_path):
    """플러그인이 내려가도 화면이 서고, 다른 칸을 저장해도 저장 글이 그대로다."""
    import driver
    helpers.fake_driver(monkeypatch, tmp_path)
    settings_page.handle_save(_f(token="T", launch_model="fake-big", chat_model="fake-small"))
    assert _vals("launch.model", "chat.model") == ("fake-big", "fake-small")
    monkeypatch.setattr(driver, "_TABLE", {})
    html = settings_page.render_page("T")
    assert _select_of(html, "launch.model")[2] == ["opus"] and _select_of(html, "chat.model")[2] == [""]
    parsed = _Form()
    parsed.feed(html)
    code, _body, loc = settings_page.handle_save(parsed.got)
    assert code == 200 and "bad=" not in loc, loc
    assert _vals("launch.model", "chat.model") == ("fake-big", "fake-small")


def test_model_and_effort_fields_carry_their_pair():
    html = settings_page.render_page("T")
    for s in defaults.SPECS:
        if s.pick not in defaults.PICKS:
            continue
        tag = _select_of(html, s.key)[0]
        use, what = s.pick.split(".")
        model = s.key if what == "model" else defaults.effort_model(s.key)
        assert f' data-mp-{what}="{model}"' in tag and f' data-mp-use="{use}"' in tag, s.key
        assert tag.count("data-mp-") == 2, s.key
    assert "data-mp-" not in _select_of(html, "launch.impl_effort_cap")[0]


def test_find_index_follows_the_model_list(monkeypatch, tmp_path):
    helpers.fake_driver(monkeypatch, tmp_path)
    src = findlist.SOURCES["settings"]
    conn = tracker.connect()
    try:
        defaults.put(conn, "driver.on", "both")
        entry, = [e for e in src.items(conn) if e.at == "launch.model"]
        assert any("fake big" in str(part) for part in entry)
        before = src.version(conn)
        assert src.version(conn) == before
        import fakedrv_core
        import driver
        monkeypatch.setattr(fakedrv_core, "MODELS", driver.Models(("fake-new",), ("low",), "fake-new"))
        assert src.version(conn) != before
    finally:
        conn.close()


def test_team_panel_lists_the_same_models(monkeypatch, tmp_path):
    import json
    import teamset_view
    helpers.fake_driver(monkeypatch, tmp_path)
    conn = tracker.connect()
    try:
        defaults.put(conn, "driver.on", "api")
        ctx = {"admin": True, "res": {s.key: defaults.resolve_spec(conn, s) for s in defaults.SPECS}}
        html = teamset_view.specs_json(ctx, options=defaults.session_options(conn))
    finally:
        conn.close()
    got = json.loads(html[html.index(">") + 1:html.rindex("</script>")])
    assert [v for v, _t in got["launch.model"]["o"]] == ["-", "fake-small", "fake-big", "opus"]       # 끝은 지금 값이자 공장값
    assert [v for v, _t in got["here.model"]["o"]] == ["haiku", "sonnet", "opus", "fable"]


def test_stored_api_model_that_is_off_says_so(monkeypatch, tmp_path):
    """플러그인은 실렸고 「구동기」가 claude 면 저장된 API 모델은 안 뜬다 — 보기는 켠 채 그렇다고 적는다."""
    import driver
    helpers.fake_driver(monkeypatch, tmp_path)
    import fakedrv_core
    monkeypatch.setattr(fakedrv_core, "MODELS", driver.Models(("fake-small", "fake-big"), ("low", "turbo"), "fake-small"))
    _seed(**{"driver.on": "claude", "launch.model": "fake-big", "launch.effort": "turbo"})
    html = settings_page.render_page("T")
    _tag, opts, on = _select_of(html, "launch.model")
    assert on == ["fake-big"] and ("fake-big", "fake-big (지금 못 쓰는 모델)") in opts
    _tag, opts, on = _select_of(html, "launch.effort")
    assert on == ["turbo"] and ("turbo", "turbo (지금 못 쓰는 effort)") in opts
    assert "disabled" not in re.search(r'<option value="fake-big"[^>]*>', html).group()
    parsed = _Form()
    parsed.feed(html)
    code, _body, loc = settings_page.handle_save(parsed.got)
    assert code == 200 and "bad=" not in loc, loc
    assert _vals("launch.model", "launch.effort") == ("fake-big", "turbo")
    _seed(**{"driver.on": "both"})
    assert "지금 못 쓰는" not in settings_page.render_page("T")


def test_locked_api_model_that_is_off_says_so(monkeypatch, tmp_path):
    import json
    import teamrange
    helpers.fake_driver(monkeypatch, tmp_path)
    monkeypatch.setattr(teamrange, "joined", lambda conn: True)
    lock = json.dumps({"value": "fake-big", "mode": "lock", "by": "a", "at": "2026-12-23T09:00:00", "seq": 1})
    _seed(**{"driver.on": "claude", defaults.TEAM_PREFIX + "launch.model": lock})
    html = settings_page.render_page("T")
    assert re.search(r'<div class="lockv"[^>]*>fake-big \(지금 못 쓰는 모델\)</div>', html)
    # 모델 고르기 칸이 없어도 effort 칸이 이 모델로 흐려지고 안내한다 — 잠긴 칸이 열쇠와 값을 싣는다
    assert '<div class="lockv" data-mp-model="launch.model" data-mp-use="session" data-mp-value="fake-big">' in html


def test_team_panel_keeps_a_team_value_outside_the_list(monkeypatch, tmp_path):
    """관리자 판은 팀 값으로도 열린다 — 보기에 없으면 첫 보기가 골라진 채 선다."""
    import json
    import teamset_view
    helpers.fake_driver(monkeypatch, tmp_path)
    conn = tracker.connect()
    try:
        defaults.put(conn, "driver.on", "claude")
        defaults.put(conn, "launch.model", "sonnet")
        tracker.setting_set(conn, defaults.TEAM_PREFIX + "launch.model", json.dumps(
            {"value": "fake-big", "mode": "default", "by": "a", "at": "2026-12-23T09:00:00", "seq": 1}))
        ctx = {"admin": True, "res": {s.key: defaults.resolve_spec(conn, s) for s in defaults.SPECS}}
        html = teamset_view.specs_json(ctx, options=defaults.session_options(conn))
    finally:
        conn.close()
    got = json.loads(html[html.index(">") + 1:html.rindex("</script>")])
    assert "fake-big" in [v for v, _t in got["launch.model"]["o"]]


def test_screen_carries_the_model_table_once_after_the_fields():
    """짝 맞추기 스크립트는 칸보다 뒤에 선다(이슈 #20644) — 앞에 서면 보기가 다 읽히기 전에 돈다."""
    html = settings_page.render_page("T")
    assert html.count('id="wd-models"') == 1
    assert html.rindex("data-mp-effort=") < html.index('id="wd-models"')
