"""설정 화면의 팀 값(이슈 #20575 task 6, 시안 `specs/2026-12-21-team-settings-20575-mockups/decisions.md` 2·3·5절) — 칸 줄의 상태마다의 HTML,
화면 머리(보기 단추·경고 한 줄), 저장이 거절한 잠긴 칸, `POST /settings/team` 의 네 동작. 팀 서버는 부르지 않는다(`teamset` 의 걸기·풀기를 대역으로)."""
import html as _html
import json
import pathlib
import re

import pytest

import defaults
import settings_page
import team_fixture
import teamjobs
import teamset
import teamset_notes
import teamset_view
import tracker
import ui

SIZE, EFFORT, CTX, CHECK, PERM, WINDOW = ("issue.size", "launch.effort", "launch.ctx_max", "update.auto_check", "launch.skip_perms", "desk.window")


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def _copy(conn, key, value, mode="default", by="minsu-gildong", at="2026-12-18T10:05:00"):
    tracker.setting_set(conn, defaults.TEAM_PREFIX + key,
                        json.dumps({"value": value, "mode": mode, "by": by, "at": at, "seq": 1}, ensure_ascii=False))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def team(conn, monkeypatch):
    """팀에 이어진 팀원 콘솔. `team(admin=True)` 면 관리자다. 때는 2026년으로 못 박는다."""
    team_fixture.joined(conn, login="me")
    monkeypatch.setattr(teamset_view, "_year", lambda: "2026")

    def make(admin=False):
        monkeypatch.setattr(teamset, "can_set", lambda c: admin)
        return conn
    return make


def _page(**kw):
    return settings_page.render_page("T", **kw)


def _row(html, key):
    """그 칸의 줄 하나 — 여는 `div` 부터 짝이 맞는 닫는 `div` 까지."""
    m = re.search(r'<div class="field set-row[^>]*data-at="%s"' % re.escape(key), html)
    assert m, f"칸 줄이 없다: {key}"
    i, depth = m.start(), 0
    for t in re.finditer(r"<(/?)div\b", html[i:]):
        depth += -1 if t.group(1) else 1
        if not depth:
            return html[i:i + t.end() + 1]
    raise AssertionError("안 닫혔다")


def _text(html):
    """보이는 글 — 아이콘 이름과 태그를 걷는다."""
    html = re.sub(r'<span class="msr[^"]*"[^>]*>[^<]*</span>', "", html)
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _line(row):
    """접힌 팀 줄(`.tm-l`)."""
    m = re.search(r'<div class="tm-l">(.*?)</div>', row, re.S)
    return m.group(1) if m else ""


def _fold(row):
    m = re.search(r'<div class="tm-d"[^>]*>(.*?)</div>', row, re.S)
    return m.group(1) if m else ""


# ── 팀에 안 이어진 콘솔 ───────────────────────────────────────────────

def test_console_outside_a_team_has_no_team_parts():
    html = _page(t=True)
    body = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
    for mark in ('class="tm ', "data-ts=", "rowmenu set-tm", 'class="tline"', "팀이 정한 칸", 'name="_ft"', "data-ft", "team-specs"):
        assert mark not in body, mark
    assert ui.TEAMSET_JS not in html


def test_panel_assets_only_on_the_admin_screen(team):
    """거는 판(이슈 #20622 에서 갈랐다)은 여는 단추가 있는 화면에만 — 팀 밖 콘솔과 팀원 화면에는 없다."""
    assert ui.TEAMPANEL_JS not in _page() and ui.TEAMPANEL_CSS not in _page()
    team()
    assert ui.TEAMPANEL_JS not in _page() and ui.TEAMPANEL_CSS not in _page() and ui.TEAMSET_JS in _page()
    team(admin=True)
    html = _page()
    assert ui.TEAMPANEL_CSS in html and html.index(ui.TEAMPANEL_JS) < html.index(ui.TEAMSET_JS) and ui.TEAMNAMES_JS not in html


def test_member_without_team_values_sees_nothing_new_in_the_rows(team):
    team()
    html = _page()
    assert 'class="tm ' not in html and "<summary" not in _row(html, SIZE)
    assert "칸 이름 옆" not in _text(re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S))


# ── 팀 줄 ────────────────────────────────────────────────────────────

def test_team_default_line_and_fold_for_a_member(team):
    c = team()
    _copy(c, SIZE, "S")
    row = _row(_page(), SIZE)
    assert _text(_line(row)) == "팀 기본값"
    assert 'aria-expanded="false"' in _line(row) and re.search(r'<div class="tm-d" id="tm-issue_size" hidden>', row)
    assert 'title="팀 관리자 minsu-gildong · 12-18 10:05"' in _line(row)
    assert _text(_fold(row)) == "팀 관리자 minsu-gildong · 12-18 10:05 이 값을 내 값으로"
    assert "<select" in row and '<option value="S" selected>' in row


def test_admin_fold_also_changes_the_team_value(team):
    c = team(admin=True)
    _copy(c, SIZE, "S")
    row = _row(_page(), SIZE)
    assert _text(_fold(row)).endswith("이 값을 내 값으로 팀 값 바꾸기")
    assert _text(_line(row)) == "팀 기본값"


def test_own_value_lines(team):
    c = team()
    _copy(c, CTX, "35")
    defaults.put(c, CTX, "50")
    row = _row(_page(), CTX)
    assert _text(_line(row)) == "내 값 · 팀과 다르다"
    assert _text(_fold(row)) == "팀 기본값 「35%」 팀 관리자 minsu-gildong · 12-18 10:05 팀 기본값 따르기"
    defaults.put(c, CTX, "35")
    row = _row(_page(), CTX)
    assert _text(_line(row)) == "내 값 · 팀과 같다" and "「" not in _fold(row)


def test_locked_row_shows_text_and_keeps_out_of_the_save_count(team):
    c = team()
    defaults.put(c, CHECK, "0")
    _copy(c, CHECK, "1", "lock")
    row = _row(_page(), CHECK)
    assert '<div class="lockv">켬</div>' in row
    assert re.match(r'<div class="field set-row" id="set-update_auto_check"', row)   # `#set-<칸>` 착지는 줄이 받는다 — 이름이 화면 밖으로 안 밀린다
    assert "<input" not in row and "data-set=" not in row and "<label" not in row
    assert _text(_line(row)) == "팀이 잠갔다"
    assert _text(_fold(row)) == "팀 관리자 minsu-gildong · 12-18 10:05 내 값 「끔」 — 풀리면 돌아온다"


def test_folded_line_never_carries_a_value_or_a_login(team):
    """시안 12절 — 280px 칸에서 한 줄이 접히지 않게 접힌 줄은 고정된 글만이다."""
    fixed = {"팀 기본값", "내 값 · 팀과 같다", "내 값 · 팀과 다르다", "팀이 잠갔다"}
    for admin in (False, True):
        c = team(admin=admin)
        for s in defaults.SPECS:
            if defaults.per_console(s):
                continue
            v = "비밀-값-표지" if s.kind == "text" else str(s.options[-1][0]) if s.options else "1"
            for mode in ("default", "lock"):
                if defaults.team_accepts(s, v):
                    _copy(c, s.key, v, mode, by="login-mark")
        c.execute("UPDATE setting SET value=replace(value,'\"lock\"','\"default\"') WHERE key LIKE 'team.srv.cs.launch.%'")
        c.commit()
        html = re.sub(r"<(script|style)\b.*?</\1>", "", _page(), flags=re.S)
        lines = re.findall(r'<div class="tm-l">(.*?)</div>', html, re.S)
        assert len(lines) > 60
        for ln in lines:
            assert _text(ln) in fixed, ln
            shown = re.sub(r' (?:title|data-tip)="[^"]*"', "", ln)
            assert "login-mark" not in shown and "비밀-값-표지" not in shown


def test_undo_lines_after_set_and_clear(team):
    c = team(admin=True)
    _copy(c, SIZE, "S")
    row = settings_page.row_html(c, SIZE, undo={"value": "M", "mode": "lock", "shown": "하루"})
    assert _text(_line(row)) == "팀 기본값으로 걸었다 되돌리기" and 'role="status"' in _line(row)
    assert _text(_fold(row)) == "전 팀 값 「하루」 · 잠금 켜진 관제소는 30초쯤 안에 받는다 팀 값 바꾸기"
    _copy(c, SIZE, "S", "lock")
    row = settings_page.row_html(c, SIZE, undo={})
    assert _text(_line(row)) == "잠금으로 걸었다 되돌리기" and _text(_fold(row)).startswith("전 팀 값 없음")
    tracker.setting_set(c, defaults.TEAM_PREFIX + SIZE, '{"mode":"","seq":3}')
    row = settings_page.row_html(c, SIZE, undo={"value": "S", "mode": "lock", "shown": "반나절"})
    assert _text(_line(row)) == "팀에서 풀었다 되돌리기" and "팀 값 바꾸기" not in _fold(row)


def test_row_html_matches_the_row_on_the_page(team):
    """갈아 끼우는 줄은 화면이 그리는 줄과 같다 — 칸마다 곁글(처리량, 찾기 건수, 마킹)까지."""
    c = team(admin=True)
    _copy(c, "launch.pace", "low", "lock")
    _copy(c, "mark.to", "keeper")
    html = _page()
    for key in ("launch.pace", "launch.queue_cap", SIZE, "search.find.todos", "mark.to", "mark.quiet", WINDOW, "view.theme"):
        assert settings_page.row_html(c, key) in html, key


# ── 관리자 손잡이 ─────────────────────────────────────────────────────

def test_admin_menu_on_every_row_but_per_console(team):
    c = team(admin=True)
    _copy(c, SIZE, "S")
    html = _page()
    row = _row(html, SIZE)
    assert 'aria-label="크기 — 팀에 걸기 메뉴"' in row and 'title="팀에 걸기"' in row
    menu = row[row.index('role="menu"'):row.index("</details>")]
    assert _text(menu[menu.index(">") + 1:]) == "크기 팀 기본값 「반나절」 팀 값 바꾸기 팀에서 풀기"
    plain = _row(html, EFFORT)
    menu = plain[plain.index('role="menu"'):plain.index("</details>")]
    assert _text(menu[menu.index(">") + 1:]) == "effort 팀에 걸기"
    for s in defaults.SPECS:
        if defaults.per_console(s) and f'data-at="{s.key}"' in html:
            assert "<summary" not in _row(html, s.key)
    assert "<summary" in _row(html, WINDOW) and "<summary" in _row(html, "view.theme")


def test_admin_specs_json_carries_what_the_panel_needs(team):
    team(admin=True)
    html = _page()
    d = json.loads(re.search(r'<script type="application/json" id="team-specs">(.*?)</script>', html, re.S).group(1))
    assert d[CTX]["b"] == [10, 90, 1] and d[CTX]["u"] == "%" and d[CTX]["l"] == "컨텍스트 상한"
    assert d[SIZE]["o"][0][0] == "S" and "r" not in d[SIZE]
    assert d[CHECK]["o"] == [["1", "켬"], ["0", "끔"]]
    shown = [s for s in defaults.SPECS if s.group != "driver" and s.key not in settings_page.PC_KEYS]     # 구동기가 하나뿐이고 공장값이면 「구동기」 칸은(이슈 #20632), 세션을 받는 다른 PC 가 없으면 `PC_KEYS` 는 안 선다(이슈 #20676)
    assert set(d) == {s.key for s in shown if not defaults.per_console(s)}
    for s in shown:                                         # 화면이 채우는 결과 문장이 서버의 `note` 와 글자까지 같다
        if defaults.per_console(s) or not teamset_notes.asks(s):
            assert defaults.per_console(s) or "r" not in d[s.key]
            continue
        for v, _lb in d[s.key].get("o") or [["7", "7"]]:
            t = d[s.key]["r"].get(v) or d[s.key]["r"]["*"]
            if "{이가}" not in t:
                assert t.replace("{v}", teamset_notes.shown(s, v)) == teamset_notes.note(s, v), (s.key, v)
    team(admin=False)
    assert 'id="team-specs"' not in _page()


# ── 머리 ─────────────────────────────────────────────────────────────

def _head(html):
    m = re.search(r'<div class="tline">(.*?)</div><!--/tline-->', html, re.S)
    return re.sub(r"<(\w+)[^>]* hidden[^>]*>.*?</\1>", "", m.group(1), flags=re.S) if m else ""


def test_view_buttons_and_filter_param(team):
    c = team()
    _copy(c, SIZE, "S")
    _copy(c, CHECK, "1", "lock")
    html = _page(t=True)
    assert re.search(r'data-tl="all" aria-pressed="false">전체 <b class="num">\d+</b>', html)
    assert re.search(r'data-tl="team" aria-pressed="true">팀이 정한 칸 <b class="num">2</b>', html)
    assert 'data-t="1"' in html and 'name="_ft"' in html
    assert re.search(r'data-fkey="t"[^>]*>.*?팀이 정한 칸', html, re.S)
    assert html.count(" data-ft") >= 2
    assert re.search(r'data-fk="team"[^>]*aria-pressed="true"', html)         # 폰 「이 화면」
    assert 'data-fk="portal"' not in html


def test_view_is_said_once_and_all_is_the_filter_total(team):
    """보기 단추가 눌린 채 서 있으니 같은 말의 칩은 없고, 「전체 N」은 필터 칸의 전체 수와 같다."""
    c = team()
    _copy(c, SIZE, "S")
    html = _page(t=True)
    assert 'data-wd-fchip="c"' in html and 'data-wd-fchip="t"' not in html
    assert re.search(r'>전체 <b class="num">(\d+)</b>', html).group(1) == re.search(r'data-wd-total-all="(\d+)"', html).group(1)


def test_my_value_is_carried_only_when_chosen(team):
    """고른 적이 없는 칸의 공장값을 거는 판이 「내 값」이라 부르지 않는다."""
    c = team(admin=True)
    _copy(c, SIZE, "S")
    assert " data-mine=" not in _row(_page(), SIZE).split(">", 1)[0]
    defaults.put(c, SIZE, "L")
    assert ' data-mine="L"' in _row(_page(), SIZE).split(">", 1)[0]


def test_admin_hint_only_before_the_first_team_value(team):
    c = team(admin=True)
    assert _text(_head(_page())) == "칸 이름 옆 에서 팀에 건다"
    _copy(c, SIZE, "S")
    assert "에서 팀에 건다" not in _text(_head(_page())) and "팀이 정한 칸 1" in _text(_head(_page()))


def test_admin_gets_the_portal_link(team, monkeypatch):
    import teamapi
    monkeypatch.setattr(teamapi, "url", lambda: "https://team.example")
    c = team(admin=True)
    _copy(c, SIZE, "S")
    html = _page(t=True)
    assert re.search(r'<a [^>]*href="https://team.example/settings"[^>]*>포털에서 받은 관제소 보기</a>', html)
    assert 'data-fk="portal"' in html


@pytest.mark.parametrize("rows, text", [
    ({"team.state": "refused"}, "팀 서버가 연결을 거절했다 · 12-18 14:02 에 받은 값"),
    ({"team.state": "upgrade"}, "업데이트해야 새 팀 값을 받는다"),
    ({"team.down_until": "2026-12-18T15:00:00"}, "팀 서버에 닿지 않는다 · 12-18 14:02 에 받은 값"),
    ({"team.down_until": "2026-12-18T15:00:00", "team.last_pull": "2026-12-18T14:55:00"}, ""),
    ({}, ""),
])
def test_warning_line(team, monkeypatch, rows, text):
    import teamsync
    monkeypatch.setattr(teamsync, "is_copy", lambda c: False)
    c = team()
    for k, v in {"team.last_pull": "2026-12-18T14:02:00", "team.last_push": "", **rows}.items():
        tracker.setting_set(c, k, v)
    assert teamset_view.warn_line(c, now="2026-12-18T14:58:00") == text


# ── 저장이 거절한 잠긴 칸 ──────────────────────────────────────────────

def test_refused_locked_row_says_the_typed_value(team):
    c = team()
    _copy(c, EFFORT, "high", "lock")
    bad = settings_page.bad_from_query({"bad": ["launch_effort"], "v_launch_effort": ["low"]})
    row = _row(_page(bad=bad), EFFORT)
    assert "effort high 저장하지 않았다 — 「effort low」" in _text(row)          # 지금 듣는 값 다음에 거절한 글
    assert 'role="alert"' in row and "set-bad" in row
    assert row.index("lockv") < row.index("set-err") < row.index('class="tm ')


def test_refused_locked_int_row_does_not_claim_a_range_error(team):
    c = team()
    _copy(c, CTX, "35", "lock")
    row = _row(_page(bad={"launch_ctx_max": "50"}), CTX)
    assert "저장하지 않았다 — 「50%」" in _text(row) and "폭 밖" not in row


def test_bad_params_outside_a_team_only_speak_for_numbers():
    html = _page(bad={"launch_effort": "low"})
    assert "저장하지 않았다" not in _row(html, EFFORT)


def test_save_line_says_how_many_other_rows_were_saved(team):
    c = team()
    _copy(c, EFFORT, "high", "lock")
    _code, _b, loc = settings_page.handle_save(_f(_form="settings", _changed="launch_effort,launch_ctx_max", launch_effort="low",
                                                  launch_ctx_max="50", _ft="1"))
    assert "bad=launch_effort" in loc and "done=1" in loc and "t=1" in loc
    assert 'data-done="1"' in _page(done=1)


# ── POST /settings/team ──────────────────────────────────────────────

@pytest.fixture
def remote(monkeypatch):
    """`teamset.set_team`·`clear_team` 대역 — 부름을 적고 사본을 고친다."""
    calls = []

    def set_team(conn, key, value, mode, *, label, shown, note):
        calls.append(("set", key, value, mode, label, shown, note))
        prev = teamset.rows(conn).get(key)
        _copy(conn, key, value, mode)
        return {"ok": True, "msg": "", "code": 200, "row": {}, "prev": dict(prev, shown="앞 글") if prev else None}

    def clear_team(conn, key):
        calls.append(("clear", key))
        prev = teamset.rows(conn).get(key)
        tracker.setting_set(conn, defaults.TEAM_PREFIX + key, '{"mode":"","seq":9}')
        return {"ok": True, "msg": "", "code": 200, "row": None, "prev": prev}
    monkeypatch.setattr(teamset, "set_team", set_team)
    monkeypatch.setattr(teamset, "clear_team", clear_team)
    warmed = []
    monkeypatch.setattr(teamset, "warm", lambda conn=None, *, find=False: warmed.append(find))
    calls_ = type("Calls", (), {"calls": calls, "warmed": warmed})
    return calls_


def test_set_sends_label_shown_and_note(team, remote):
    team(admin=True)
    code, out = teamset_view.handle(_f(key=CTX, act="set", value="40", mode="default", confirm="1"))
    assert code == 200 and out["ok"] and out["prev"] is None
    s = defaults.spec(CTX)
    assert remote.calls == [("set", CTX, "40", "default", "세션 발사 기본값 · 컨텍스트 상한", "40%", teamset_notes.note(s, "40"))]
    assert "팀 기본값으로 걸었다" in out["row"] and remote.warmed == [False]


def test_set_refuses_bad_values_and_missing_confirm(team, remote):
    team(admin=True)
    code, out = teamset_view.handle(_f(key=CTX, act="set", value="400", mode="lock", confirm="1"))
    assert code == 400 and out["bad"] == defaults.reject(CTX, "400")
    ask = next(s for s in defaults.SPECS if teamset_notes.asks(s) and s.kind == "bool")
    code, out = teamset_view.handle(_f(key=ask.key, act="set", value="1", mode="lock"))
    assert code == 400 and not out["ok"]
    for form in (_f(key="no.such", act="set", value="1", mode="lock"), _f(key=SIZE, act="set", value="S", mode="x"),
                 _f(key=SIZE, act="nope"), _f(key=SIZE, act="set", value="없는 값", mode="lock")):
        assert teamset_view.handle(form)[0] == 400
    assert remote.calls == []


def test_undo_draws_the_plain_row(team, remote):
    team(admin=True)
    out = teamset_view.handle(_f(key=SIZE, act="set", value="S", mode="default", undo="1"))[1]
    assert "되돌리기" not in out["row"] and "팀 기본값" in out["row"]


def test_clear_and_failure(team, remote, monkeypatch):
    c = team(admin=True)
    _copy(c, SIZE, "S")
    out = teamset_view.handle(_f(key=SIZE, act="clear"))[1]
    assert out["ok"] and out["prev"]["value"] == "S" and "팀에서 풀었다" in out["row"]
    monkeypatch.setattr(teamset, "clear_team", lambda conn, key: {"ok": False, "msg": teamset.DOWN_MSG, "code": 0, "row": None, "prev": None})
    code, out = teamset_view.handle(_f(key=SIZE, act="clear"))
    assert code == 200 and out == {"ok": False, "msg": "팀 서버가 답하지 않는다", "code": 0, "row": None, "prev": None}


def test_own_and_follow_save_at_once(team, remote):
    c = team()
    _copy(c, CTX, "35")
    out = teamset_view.handle(_f(key=CTX, act="own"))[1]
    r = defaults.resolve(c, CTX)
    assert out["ok"] and (r.src, r.raw) == ("own", "35") and "내 값 · 팀과 같다" in out["row"]
    out = teamset_view.handle(_f(key=CTX, act="follow"))[1]
    assert out["ok"] and defaults.resolve(c, CTX).src == "team" and "이 값을 내 값으로" in out["row"]
    assert remote.warmed == [False, False]


def test_see_redraws_the_row_and_changes_nothing(team, remote):
    """고르면 바로 걸리는 칸이 남은 뒤 화면이 팀 줄만 새로 받는다 — 읽기만 한다."""
    c = team()
    _copy(c, CTX, "35")
    defaults.put(c, CTX, "50")
    before = c.execute("SELECT * FROM setting ORDER BY key").fetchall()
    code, out = teamset_view.handle(_f(key=CTX, act="see"))
    assert code == 200 and out["ok"] and "내 값 · 팀과 다르다" in out["row"] and remote.warmed == []
    assert [tuple(r) for r in c.execute("SELECT * FROM setting ORDER BY key")] == [tuple(r) for r in before]


def test_own_and_follow_on_a_row_locked_meanwhile(team, remote):
    c = team()
    defaults.put(c, CTX, "50")
    _copy(c, CTX, "35", "lock")
    for act in ("own", "follow"):
        code, out = teamset_view.handle(_f(key=CTX, act=act))
        assert code == 409 and out["msg"] == "팀이 잠갔다" and "lockv" in out["row"]
    assert defaults.resolve(c, CTX).own == "50"


def test_follow_leaves_a_hand_line_for_the_pace(team, remote, monkeypatch):
    import pace
    c = team()
    seen = []
    monkeypatch.setattr(pace, "note_hand", lambda conn, old, new, **kw: seen.append((old, new)))
    defaults.put(c, "launch.pace", "high")
    _copy(c, "launch.pace", "low")
    teamset_view.handle(_f(key="launch.pace", act="follow"))
    assert seen == [("high", "low")]


def test_route_is_registered_and_checks_the_token():
    import console
    r = console.POST_ROUTES.resolve("POST", teamset_view.PATH)
    assert r is not None and r.auth == "field" and r.body == "form" and r.resp == "json"
    assert console.GET_ROUTES.resolve("GET", teamset_view.PATH) is None


# ── POST /settings/team — 진짜 걸기·풀기(`teamset`)를 팀 서버 대역으로 지난다 ───────────────────────

PACE = "launch.pace"


def _srv_row(key, value, mode="default", by="me"):
    return {"key": key, "value": value, "mode": mode, "label": "", "shown": "", "note": "", "by": by, "updated": "2026-12-21T09:00:00"}


@pytest.fixture
def srv(conn, monkeypatch):
    """관리자인 팀원 콘솔과 팀 서버 대역(`FakeApi`) — 답이 없는 길은 못 닿음이다. 데우기는 부름만 적는다."""
    import teamjobs
    team_fixture.joined(conn, login="me")
    tracker.setting_set(conn, teamset.API_KEY, "ok")
    tracker.setting_set(conn, teamjobs.ROLE_KEY, "admin")
    monkeypatch.setattr(teamset_view, "_year", lambda: "2026")
    warmed = []
    monkeypatch.setattr(teamset, "warm", lambda conn=None, *, find=False: warmed.append(find))
    api = team_fixture.FakeApi(monkeypatch)
    api.warmed = warmed
    return api


def _sent(api):
    return [json.loads(c[2]) for c in api.calls if c[0] == "POST"]


def test_server_set_default_then_undo(srv, conn):
    srv.on("POST", f"/console-settings/{PACE}", 200,
           {"setting": _srv_row(PACE, "low"), "prev": _srv_row(PACE, "high", "lock"), "epoch": "e0", "seq": 40})
    srv.on("POST", f"/console-settings/{PACE}", 200,
           {"setting": _srv_row(PACE, "high", "lock"), "prev": _srv_row(PACE, "low"), "epoch": "e0", "seq": 41})
    code, out = teamset_view.handle(_f(key=PACE, act="set", value="low", mode="default", confirm="1"))
    assert code == 200 and out["ok"] and out["prev"]["value"] == "high"
    sent = _sent(srv)[0]
    assert (sent["value"], sent["mode"]) == ("low", "default") and sent["label"].endswith("처리량 단계") and sent["note"]
    assert defaults.resolve(conn, PACE).src == "team" and srv.warmed == [False]
    assert _text(_line(out["row"])) == "팀 기본값으로 걸었다 되돌리기"
    assert _text(_fold(out["row"])).startswith("전 팀 값 「") and "· 잠금" in _fold(out["row"])      # 앞 행이 잠금이었다
    # 되돌리기는 앞 행을 다시 거는 일이라 `undo=1` 로 오고, 답 줄은 건 뒤 줄을 다시 세우지 않는다
    code, out = teamset_view.handle(_f(key=PACE, act="set", value="high", mode="lock", confirm="1", undo="1"))
    assert out["ok"] and "되돌리기" not in out["row"] and defaults.resolve(conn, PACE).src == "lock"


def test_server_set_lock_and_first_time(srv, conn):
    srv.on("POST", f"/console-settings/{SIZE.replace('.', '.')}", 200,
           {"setting": _srv_row(SIZE, "S", "lock"), "prev": None, "epoch": "e0", "seq": 5})
    code, out = teamset_view.handle(_f(key=SIZE, act="set", value="S", mode="lock"))
    assert out["ok"] and out["prev"] is None
    assert _text(_line(out["row"])) == "잠금으로 걸었다 되돌리기" and "전 팀 값 없음" in _fold(out["row"])


def test_server_clear(srv, conn):
    _copy(conn, SIZE, "S")
    srv.on("POST", f"/console-settings/{SIZE}/clear", 200,
           {"setting": None, "prev": _srv_row(SIZE, "S"), "epoch": "e0", "seq": 6})
    code, out = teamset_view.handle(_f(key=SIZE, act="clear"))
    assert code == 200 and out["ok"] and out["prev"]["value"] == "S"
    assert _text(_line(out["row"])) == "팀에서 풀었다 되돌리기" and defaults.resolve(conn, SIZE).src == "factory"
    assert srv.warmed == [False]


def test_server_set_asks_for_confirm_and_never_calls(srv, conn):
    ask = next(s for s in defaults.SPECS if teamset_notes.asks(s) and s.kind == "bool")
    code, out = teamset_view.handle(_f(key=ask.key, act="set", value="1", mode="lock"))
    assert code == 400 and out["msg"] == "확인하지 않았다" and out["row"] is None
    code, out = teamset_view.handle(_f(key=ask.key, act="set", value="1", mode="lock", confirm="0"))
    assert code == 400 and srv.calls == []
    srv.on("POST", f"/console-settings/{ask.key}", 200, {"setting": _srv_row(ask.key, "1", "lock"), "prev": None, "epoch": "e0", "seq": 7})
    code, out = teamset_view.handle(_f(key=ask.key, act="set", value="1", mode="lock", confirm="1"))
    assert code == 200 and out["ok"] and _sent(srv)[0]["note"] == teamset_notes.note(ask, "1")


def test_server_bad_value_says_why_under_the_cell(srv):
    code, out = teamset_view.handle(_f(key=CTX, act="set", value="abc", mode="default"))
    assert code == 400 and out["bad"] == out["msg"] == defaults.reject(CTX, "abc") and srv.calls == []
    code, out = teamset_view.handle(_f(key=SIZE, act="set", value="XL", mode="default"))
    assert code == 400 and out["bad"] and srv.calls == []
    code, out = teamset_view.handle(_f(key="launch.pace", act="set", value="low", mode="forever"))
    assert code == 400 and out["msg"] == "모르는 방식이다"
    assert srv.calls == []


def test_server_says_not_admin_and_the_menu_goes(srv, conn):
    import teamjobs
    srv.on("POST", f"/console-settings/{SIZE}", 403, {"error": "forbidden"})
    code, out = teamset_view.handle(_f(key=SIZE, act="set", value="S", mode="lock"))
    assert code == 200 and (out["ok"], out["msg"], out["prev"], out["row"]) == (False, "이제 팀 관리자가 아니다", None, None)
    assert teamjobs.my_role(conn) == "member" and not teamset.can_set(conn)
    assert defaults.resolve(conn, SIZE).team is None                         # 사본은 그대로다
    _copy(conn, SIZE, "S")
    assert "<summary" not in _row(_page(), SIZE)                             # 다시 열면 걸기 메뉴가 사라진다


def test_server_silent(srv, conn):
    code, out = teamset_view.handle(_f(key=SIZE, act="set", value="S", mode="lock"))        # 맞는 답이 없다 = 못 닿음
    assert code == 200 and not out["ok"] and out["msg"] == teamset.DOWN_MSG and out["row"] is None
    assert defaults.resolve(conn, SIZE).team is None and srv.warmed == []
    code, out = teamset_view.handle(_f(key=SIZE, act="clear"))
    assert not out["ok"] and out["msg"] == teamset.DOWN_MSG


def test_server_does_not_know_the_endpoint(srv, conn):
    srv.on("POST", f"/console-settings/{SIZE}", 404, {"error": "nf"})
    out = teamset_view.handle(_f(key=SIZE, act="set", value="S", mode="lock"))[1]
    assert not out["ok"] and out["msg"] == teamset.OLD_MSG and teamset.api_state(conn) == "old"


def test_server_own_and_follow_do_not_call_the_server(srv, conn):
    _copy(conn, CTX, "35")
    out = teamset_view.handle(_f(key=CTX, act="own"))[1]
    assert out["ok"] and defaults.resolve(conn, CTX).own == "35" and "내 값 · 팀과 같다" in out["row"]
    out = teamset_view.handle(_f(key=CTX, act="follow"))[1]
    assert out["ok"] and defaults.resolve(conn, CTX).own is None and "이 값을 내 값으로" in out["row"]
    assert srv.calls == [] and srv.warmed == [False, False]


def test_server_locked_row_refuses_own_and_follow_but_admin_may_still_set(srv, conn):
    defaults.put(conn, CTX, "50")
    _copy(conn, CTX, "35", "lock")
    for act in ("own", "follow"):
        code, out = teamset_view.handle(_f(key=CTX, act=act))
        assert code == 409 and not out["ok"] and out["msg"] == "팀이 잠갔다" and "lockv" in out["row"]
    srv.on("POST", f"/console-settings/{CTX}", 200, {"setting": _srv_row(CTX, "40", "default"), "prev": _srv_row(CTX, "35", "lock"),
                                                     "epoch": "e0", "seq": 9})
    code, out = teamset_view.handle(_f(key=CTX, act="set", value="40", mode="default"))
    assert code == 200 and out["ok"] and defaults.resolve(conn, CTX).src == "own"


# ── 콘솔의 라우트를 지나 ──────────────────────────────────────────────

def test_route_end_to_end(srv, conn, monkeypatch):
    import auth
    from helpers import LiveConsole
    monkeypatch.setattr(auth, "_token_source", lambda: "tok")
    srv.on("POST", f"/console-settings/{SIZE}", 200, {"setting": _srv_row(SIZE, "S"), "prev": None, "epoch": "e0", "seq": 5})
    with LiveConsole() as c:
        code, _loc, body = c.post(teamset_view.PATH, {"key": SIZE, "act": "set", "value": "S", "mode": "default"}, token="tok")
        out = json.loads(body)
        assert code == 200 and out["ok"] and 'data-at="issue.size"' in out["row"]
        code, _loc, body = c.post(teamset_view.PATH, {"key": SIZE, "act": "clear"}, token="wrong")
        assert code == 403 and json.loads(body)["ok"] is False
        code, _loc, body = c.post(teamset_view.PATH, {"key": "no.such", "act": "set"}, token="tok")
        assert code == 400 and json.loads(body)["msg"] == "모르는 칸이다"
        code, _loc, body = c.post(teamset_view.PATH, {"key": SIZE, "act": "own"}, token="tok")        # 빈 글도 읽는 폼 — 값 없는 동작
        assert code == 200 and json.loads(body)["ok"]
    assert len(_sent(srv)) == 1


def test_team_menu_summary_does_not_advertise_the_dot_key():
    """설정 칸에서는 `.` 가 줄 메뉴를 안 연다 — 툴팁 끝 키 표에서 `.set-tm` 요약이 일반 행 메뉴 줄(`.`)보다 먼저 맞아 빈 키를 얻는다."""
    import keytable
    acts = [(sel, key) for sel, key, _ in keytable.ACTS]
    assert acts.index(("details.set-tm>summary", "")) < acts.index(("details.rowmenu>summary", "."))
    enter = [r for r in keytable.ROWS if r.keys == ("Enter",) and r.when in (".set-tm", ".set .tm")]
    assert len(enter) == 2 and all(r.by == ("web/teamset.js",) for r in enter)


# ── 실물에서 갈렸던 자리(Task 6d) ─────────────────────────────────────

def test_empty_view_text_and_button_share_one_box(team):
    team()
    html = _page(t=True)
    box = html[html.index('data-wd-fzero'):]
    assert "data-tall" in box[:box.index("</div>")]                         # 글과 「전체 보기」가 한 카드다


def _rule(css, sel):
    return re.search(r"(?m)^%s\{([^}]*)\}" % re.escape(sel), css).group(1)


def test_unsaved_line_and_undo_wrap_instead_of_being_cut():
    css = (pathlib.Path(__file__).parent.parent / "web" / "settings.css").read_text(encoding="utf-8")
    assert "nowrap" not in _rule(css, ".set-was")                           # 꼬리 「내 값만 바뀐다」가 말줄임에 먹힌다
    assert "flex-wrap:wrap" in _rule(css, ".tm .tm-l")                          # 큰 글자에서 「되돌리기」가 설명 칸 밑에 깔려 안 눌린다
