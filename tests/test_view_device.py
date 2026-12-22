"""팀 값이 바뀔 때 기기 사본(`wd.view`)을 가진 브라우저가 보는 것(이슈 #20575 리뷰) — 떠나기·「팀 기본값 따르기」·풀기 뒤에는 서버 값이
이기고, 바뀐 것 없는 10분 채우기는 못 남긴 기기 값을 버리지 않는다.

기기 하나(`Dev`)는 저장소 `wd.view` 를 들고 문서를 열 때마다 진짜 뿌리 속성(`view.state`·`root_attrs`)과 진짜 머리 인라인·`web/view.js` 를 node 로
돌린다. 서버 시계(`tracker._now`)와 기기 시계는 시험이 쥔다 — 같은 초에 겹치는 때를 재려는 것이다."""
import json
import re

import pytest

import defaults
import team_fixture
import teamapply
import teamschema
import teamset
import teamsync
import tracker
import view
from test_view_js import _run

THEME = "view.theme"


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    yield c
    c.close()


@pytest.fixture
def clock(monkeypatch):
    """서버 시계 — `clock("10:00:05")` 로 옮긴다."""
    at = ["2026-12-21T10:00:00"]
    monkeypatch.setattr(tracker, "_now", lambda: at[0])

    def to(hms):
        at[0] = "2026-12-21T" + hms
    return to


class Dev:
    """브라우저 하나 — 저장소를 들고 다닌다. `open` 이 문서를 연다(→ 보이는 테마)."""

    def __init__(self, conn):
        self.conn, self.store = conn, None

    def _doc(self, post="", mode="ok", at=None):
        attrs = dict(re.findall(r' (data-[a-z-]+)="([^"]*)"', view.root_attrs(view.state(self.conn, None))))
        pre = f"mode = {json.dumps(mode)};" + (f"store['wd.view'] = {json.dumps(json.dumps(self.store))};" if self.store else "")
        if at:                                            # 기기 시계 — 시각대 없는 글을 그대로 낸다
            pre += f"var RD = Date; Date = class extends RD {{ constructor(...a){{ if (a.length) super(...a); else super({json.dumps(at)}); }} }};"
        r = _run(post, pre=pre, attrs=attrs)
        self.store = r["store"]
        return r

    def open(self, **kw):
        return self._doc(**kw)["a"]["data-theme"]

    def pick(self, theme, *, saved=True, at=None):
        """테마를 고른다 — `saved` 면 서버에도 남는다(`settings_page.handle_save` 가 부르는 `defaults.put`)."""
        r = self._doc(f"wdView.setTheme({json.dumps(theme)})", mode="ok" if saved else "500", at=at)
        assert r["store"]["pending"] == ([] if saved else ["theme"]) and r["store"]["theme"] == theme
        if saved:
            defaults.put(self.conn, THEME, theme)


def fill(conn, monkeypatch, *rows, head):
    api = team_fixture.FakeApi(monkeypatch)
    api.on("GET", "/console-settings", 200, {"settings": list(rows), "head": head})
    assert teamset.fill(conn) == "ok"


def srow(value, mode="default", key=THEME):
    return {"key": key, "value": value, "mode": mode, "label": "", "shown": "", "note": "", "by": "alice", "updated": "2026-12-21T09:00:00"}


def journal(conn, seq, op, value="", mode="default"):
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="bob", after=[], seen=None)
    with teamschema.applying(conn, "t"):
        teamapply.apply(conn, {"seq": seq, "tx": seq, "at": "2026-12-21T09:00:00", "by": "alice", "via": "console", "entity": "console_setting",
                               "op": op, "id": THEME, "issue_id": None, "fields": [], "data": srow(value, mode)}, ctx)


def at(conn):
    return view.state(conn, None)["at"]


# ── 떠나기·따르기 ─────────────────────────────────────────────────────

@pytest.mark.parametrize("later", ["10:00:00", "10:30:00"])                # 같은 초에 떠나도, 한참 뒤에 떠나도
def test_leave_gives_the_browser_back_my_value(conn, clock, monkeypatch, later):
    fill(conn, monkeypatch, srow("term-dark"), head=5)
    dev = Dev(conn)
    assert dev.open() == "term-dark"
    before = at(conn)
    clock(later)
    assert teamsync.leave(conn)[0] == 0
    assert at(conn) > before
    assert dev.open() == "default" and dev.open() == "default"             # 팀 테마가 기기에 남지 않는다


def test_leave_from_lock_shows_my_own_theme(conn, clock, monkeypatch):
    defaults.put(conn, THEME, "term-hc")
    fill(conn, monkeypatch, srow("term-dark", "lock"), head=5)
    dev = Dev(conn)
    assert dev.open() == "term-dark"
    teamsync.leave(conn)
    assert dev.open() == "term-hc"


def test_leave_without_any_view_value_keeps_a_pending_pick(conn, clock, monkeypatch):
    """팀이 보기 값을 건 적이 없으면 떠나도 `at` 이 움직이지 않는다 — 못 남긴 내 테마가 산다."""
    fill(conn, monkeypatch, srow("low", key="launch.pace"), head=5)
    dev = Dev(conn)
    dev.pick("term-hc", saved=False, at="2026-12-21T10:01:00")
    clock("10:30:00")
    teamsync.leave(conn)
    assert at(conn) == "" and dev.open(mode="500") == "term-hc"


@pytest.mark.parametrize("pick_at, follow_at", [("10:00:00", "10:00:00"), ("10:05:00", "10:05:00"), ("10:05:00", "10:06:00")])
def test_follow_right_after_picking_my_theme(conn, clock, monkeypatch, pick_at, follow_at):
    """내 테마를 고르고 같은 초에 「팀 기본값 따르기」를 눌러도 팀 테마가 선다."""
    fill(conn, monkeypatch, srow("term-dark"), head=5)
    dev, other = Dev(conn), Dev(conn)
    assert dev.open() == "term-dark"
    clock(pick_at)
    dev.pick("term-hc")
    assert dev.open() == "term-hc" and other.open() == "term-hc"           # 다시 연 문서가 기기 사본의 `srv` 를 그 초로 맞췄다
    clock(follow_at)
    defaults.follow_team(conn, THEME)
    assert dev.open() == "term-dark" and other.open() == "term-dark"
    # 반대쪽 — 따르기 바로 뒤에 다시 고르면 고른 값이 이긴다(다른 기기에서도)
    dev.pick("term-hc")
    assert dev.open() == "term-hc" and other.open() == "term-hc"


def test_follow_without_my_value_moves_nothing(conn, clock, monkeypatch):
    fill(conn, monkeypatch, srow("term-dark"), head=5)
    before = at(conn)
    clock("10:30:00")
    defaults.follow_team(conn, THEME)
    assert at(conn) == before


def test_release_in_the_same_second_reaches_the_browser(conn, clock, monkeypatch):
    fill(conn, monkeypatch, srow("term-dark", "lock"), head=5)
    dev = Dev(conn)
    assert dev.open() == "term-dark"
    journal(conn, 6, "delete")
    assert dev.open() == "default"
    journal(conn, 7, "upsert", "term-light")
    assert dev.open() == "term-light"
    fill(conn, monkeypatch, head=8)                                        # 일지 대신 채우기가 풀림을 먼저 알았다
    assert dev.open() == "default"


# ── 바뀐 것 없는 채우기 ───────────────────────────────────────────────

@pytest.mark.parametrize("rows", [[srow("term-dark")], []], ids=["team default", "released"])
def test_pending_pick_survives_ticks_that_change_nothing(conn, clock, monkeypatch, rows):
    fill(conn, monkeypatch, srow("term-dark"), head=5)
    fill(conn, monkeypatch, *rows, head=6)                                 # 풀린 자리 표지도 10분마다 다시 적힌다
    dev = Dev(conn)
    dev.open()
    before = at(conn)
    clock("10:05:00")
    dev.pick("term-hc", saved=False, at="2026-12-21T10:05:00")
    for n, hms in enumerate(("10:10:00", "10:20:00")):
        clock(hms)
        fill(conn, monkeypatch, *rows, head=20 + n)
    assert at(conn) == before
    assert json.loads(tracker.setting_get(conn, defaults.TEAM_PREFIX + THEME))["seq"] == 21      # 순번은 따라간다
    assert dev.open(mode="500") == "term-hc" and dev.store["pending"] == ["theme"]


@pytest.mark.parametrize("new", [srow("term-light"), srow("term-dark", "lock"), None], ids=["value", "lock", "release"])
def test_pending_pick_yields_when_the_team_really_changed(conn, clock, monkeypatch, new):
    fill(conn, monkeypatch, srow("term-dark"), head=5)
    dev = Dev(conn)
    dev.open()
    dev.pick("term-hc", saved=False, at="2026-12-21T10:05:00")
    clock("10:10:00")
    fill(conn, monkeypatch, *([new] if new else []), head=9)
    assert dev.open(mode="500") == (new["value"] if new else "default")


def test_history_of_a_value_never_seen_here_moves_nothing(conn, clock, monkeypatch):
    """걸린 적을 이 콘솔이 못 본 칸의 풀림 일지는 화면에 바꿀 것이 없다."""
    fill(conn, monkeypatch, head=0)
    journal(conn, 3, "delete")
    assert at(conn) == ""


def test_after_keeps_order_as_text_and_as_date():
    for a, b in (("2026-12-21T10:00:00", "2026-12-21T10:00:00.001"), ("2026-12-21T10:00:00.001", "2026-12-21T10:00:00.002"),
                 ("2026-12-21T10:00:00.999", "2026-12-21T10:00:01.000"), ("2026-12-31T23:59:59.999", "2027-01-01T00:00:00.000")):
        assert view._after(a) == b and b > a
