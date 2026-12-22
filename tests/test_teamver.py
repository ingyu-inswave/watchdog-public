"""콘솔과 팀 서버의 판 상태 `teamver`(이슈 #2294 판 D 3.4) — 상태 넷·바뀔 때만 쓰기·들어설 때 알림 한 건·띠.

DB 는 루트 conftest 가 시험마다 임시 파일로 돌린다. 이 콘솔의 판은 import 때 얼린 `teamver._MINE` 을 갈아 끼워 정한다
(`release.COMPAT` 을 바꿔도 콘솔 쪽은 그대로다). 알림 발송처는 conftest 가 막았고 원장 행만 센다."""
import json
import sqlite3
import time

import pytest

import config
import deploymark
import helpers
import notify
import team_fixture
import teamapi
import teamver
import tracker
import updateinfo

H = "x-watchdog-server-version"
REFUSED = {"error": "upgrade_required", "server_version": "7.1", "min_version": 6, "console_version": "5.7"}


def _state():
    c = tracker.connect()
    try:
        return teamver.state(c)
    finally:
        c.close()


def _notes():
    c = tracker.connect()
    try:
        return c.execute("SELECT COUNT(*) FROM notification WHERE kind='team_link'").fetchone()[0]
    finally:
        c.close()


def _mine(monkeypatch, k, n):
    monkeypatch.setattr(teamver, "_MINE", (k, n))


# ── 판 가르기 ────────────────────────────────────────────────────────

def test_judge_four_states_transitions(monkeypatch):
    _mine(monkeypatch, 5, 7)
    assert teamver.observe(200, {H: "5.40"}, {"issue": {}}) == "behind"
    assert _state()["state"] == "behind" and _state()["server"] == "5.40" and _state()["mine"] == "5.7"
    assert teamver.observe(426, {}, dict(REFUSED)) == "blocked"
    st = _state()
    assert st["state"] == "blocked" and st["server"] == "7.1" and st["min"] == 6
    assert teamver.observe(401, {}, {"error": "bad_token"}) == "token"
    assert _state()["state"] == "token" and _state()["server"] == "7.1"
    _mine(monkeypatch, 5, 40)
    assert teamver.observe(200, {H: "5.40"}, {"issue": {}}) == "ok"
    assert _state()["state"] == "ok"


def test_cn_zero_is_ok_even_if_server_newer(monkeypatch):
    _mine(monkeypatch, 5, 0)
    assert teamver.observe(200, {H: "5.900"}, {}) == "ok"


def test_same_compat_release_behind_is_behind(monkeypatch):
    _mine(monkeypatch, 5, 7)
    assert teamver.observe(200, {H: "5.40"}, {}) == "behind"


def test_compat_behind_within_lag_is_behind(monkeypatch):
    _mine(monkeypatch, 4, 50)
    assert teamver.observe(200, {H: "5.1"}, {}) == "behind"


def test_judge_and_parse_are_pure():
    assert teamver.parse(" 5.40 ") == (5, 40) and teamver.parse("5") is None and teamver.parse("") is None
    assert teamver.judge(None, (1, 1)) == "ok"
    assert teamver.judge((5, 3), (6, 0)) == "ok"          # 서버가 옛 판이어도 콘솔은 받는다
    assert teamver.judge((5, 3), (5, 2)) == "behind"


def test_me_ok_false_keeps_blocked(monkeypatch):
    _mine(monkeypatch, 2, 5)
    teamver.observe(426, {}, dict(REFUSED))
    assert _notes() == 1
    me = {"login": "a", "version": {"server": "5.40", "min": 3, "console": "2.5", "ok": False}}
    teamver.observe(200, {}, me)
    assert _state()["state"] == "blocked" and _notes() == 1           # 판 문 밖 me 의 200 은 막힘을 안 지운다
    _mine(monkeypatch, 5, 40)
    me["version"]["ok"] = True
    assert teamver.observe(200, {}, me) == "ok" and _state()["state"] == "ok"


def test_no_rewrite_when_same_state_across_connections(monkeypatch):
    _mine(monkeypatch, 5, 7)
    assert teamver.observe(426, {}, dict(REFUSED), now="2026-12-05T10:00:00") == "blocked"
    c = tracker.connect()
    before = (c.execute("SELECT value, updated FROM setting WHERE key='team.link'").fetchone())
    c.close()
    assert json.loads(before[0])["since"] == "2026-12-05T10:00:00"
    time.sleep(1.1)                                                     # updated 가 초 단위라 바뀌면 보인다
    assert teamver.observe(426, {}, dict(REFUSED), now="2026-12-05T11:00:00") is None
    c = tracker.connect()
    after = (c.execute("SELECT value, updated FROM setting WHERE key='team.link'").fetchone())
    c.close()
    assert tuple(after) == tuple(before)


def test_net_failure_changes_nothing(monkeypatch):
    _mine(monkeypatch, 5, 7)
    assert teamver.observe(0, {}, {"error": "net", "message": "x"}) is None
    c = tracker.connect()
    assert c.execute("SELECT COUNT(*) FROM setting WHERE key='team.link'").fetchone()[0] == 0
    c.close()
    assert teamver.observe(503, {H: "9.9"}, {"error": "x"}) is None and _state() == {}


def test_notify_once_per_entry(monkeypatch):
    _mine(monkeypatch, 5, 7)
    teamver.observe(426, {}, dict(REFUSED), now="2026-12-05T10:00:00")
    teamver.observe(426, {}, dict(REFUSED), now="2026-12-05T10:01:00")
    assert _notes() == 1
    _mine(monkeypatch, 7, 1)
    teamver.observe(200, {H: "7.1"}, {}, now="2026-12-05T10:02:00")
    _mine(monkeypatch, 5, 7)
    teamver.observe(426, {}, dict(REFUSED), now="2026-12-05T10:03:00")
    assert _notes() == 2                                                # 같은 서버에서 다시 막혀도 들어섬마다 한 건
    teamver.observe(401, {}, {"error": "no_token"}, now="2026-12-05T10:04:00")
    assert _notes() == 3
    c = tracker.connect()
    rows = c.execute("SELECT title, url, prio, kind, refs FROM notification WHERE kind='team_link' ORDER BY id").fetchall()
    c.close()
    # 팀 서버가 거절한 알림은 이상 갈래다 — 종류 기본(기록)을 호출부 `lane="alert"` 가 올린다(이슈 #20415 판 3)
    assert [notify.row_lane(r) for r in rows] == ["alert"] * 3
    assert rows[0][0] == "팀 이슈 맞추기가 멈췄다 — 콘솔을 갱신하라" and rows[0][1].endswith("/team") and rows[0][2] == 4
    assert rows[2][0] == "팀 연결이 끊겼다 — 연결 토큰을 새로 받아라"


def test_other_401_errors_are_not_token(monkeypatch):
    _mine(monkeypatch, 5, 7)
    assert teamver.observe(401, {}, {"error": "other"}) is None and _state() == {}


def test_observe_never_raises_and_skips_locked_db(monkeypatch):
    _mine(monkeypatch, 5, 7)
    holder = sqlite3.connect(tracker.DB_PATH, isolation_level=None)
    tracker.connect().close()                                           # 표를 먼저 깐다
    holder.execute("BEGIN IMMEDIATE")
    try:
        t0 = time.monotonic()
        out = teamver.observe(426, {}, dict(REFUSED))
        assert time.monotonic() - t0 < 2.5 and out is None
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    monkeypatch.setattr(teamver, "classify", lambda *a, **k: 1 / 0)
    assert teamver.observe(200, {}, {}) is None


# ── 띠 ───────────────────────────────────────────────────────────────

def _set_state(state, server="7.1", mn=6):
    c = tracker.connect()
    tracker.setting_set(c, teamver.KEY, json.dumps({"state": state, "server": server, "min": mn, "mine": "5.7",
                                                     "since": "2026-12-05T10:00:00"}))
    c.close()


def test_band_silent_after_leave(monkeypatch):
    """401 로 빨간 띠가 선 뒤 팀을 떠나면 띠가 사라진다 — 떠난 콘솔은 서버를 다시 부르지 않는다(판 D 최종 리뷰)."""
    import tracker
    monkeypatch.setattr(teamapi, "url", lambda: "https://t.example")
    _mine(monkeypatch, 5, 7)
    _set_state("token")
    assert teamver.band("/issues")
    c = tracker.connect()
    try:
        tracker.setting_set(c, "team.state", "left")
    finally:
        c.close()
    assert teamver.band("/issues") == ""


def test_band_writes_update_command_from_install_json(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".watchdog").mkdir()
    inst = tmp_path / ".watchdog" / "install.json"
    inst.write_text(json.dumps({"src": "/x/my clone", "release": "5.7", "at": "2026-12-05T10:00:00"}), encoding="utf-8")
    monkeypatch.setattr(teamapi, "url", lambda: "https://t.example")
    _mine(monkeypatch, 5, 7)
    assert teamver.band("/issues") == ""                                # 상태 없음
    _set_state("ok")
    assert teamver.band("/issues") == ""
    _set_state("blocked")
    b = teamver.band("/issues")
    assert 'class="sinkband"' in b and 'role="alert"' in b and "팀 이슈 맞추기가 멈췄다 — 갱신" in b
    assert "cd &#x27;/x/my clone&#x27; &amp;&amp; git pull --ff-only &amp;&amp; bin/install --update" in b and "최저 호환 6" in b
    inst.unlink()
    assert "공개 클론에서 git pull --ff-only &amp;&amp; bin/install --update" in teamver.band("/issues")
    _set_state("blocked", mn=None)
    assert "최저 호환 모름" in teamver.band("/issues")
    _set_state("behind", server="5.40")
    b = teamver.band("/issues")
    assert 'class="stalechip on-bar"' in b and "새 버전 r40 — 갱신" in b
    _set_state("behind", server="6.1")
    assert "서버 API 가 바뀌었다(호환 6) — 갱신" in teamver.band("/issues")
    _set_state("token")
    b = teamver.band("/issues")
    assert 'class="sinkband"' in b and "https://t.example/token" in b and teamapi.token_file() in b


def test_band_links_the_update_screen_when_this_console_must_go_up(monkeypatch):
    """뒤처짐은 칩 글이, 멈춤은 펼친 줄이 업데이트 화면(`/update`, 이슈 #20310)으로 잇는다 — 명령은 펼침에 그대로. 끊김은 연결 일이라 잇지 않는다.
    띠 글의 관제소 버전은 「버전」이다(판단 37 — 「판」은 이슈의 판이다)."""
    monkeypatch.setattr(teamapi, "url", lambda: "https://t.example")
    _mine(monkeypatch, 5, 7)
    _set_state("behind", server="5.40")
    b = teamver.band("/issues")
    assert '<summary><span class="msr" aria-hidden="true">history</span> <a href="/update">새 버전 r40 — 갱신</a></summary>' in b
    assert "bin/install" in b[b.index("stalechip-more"):] and "판" not in b
    _set_state("behind", server="5.x")
    assert '<a href="/update">새 버전 — 갱신</a>' in teamver.band("/issues")
    _set_state("blocked")
    b = teamver.band("/issues")
    more = b[b.index("sinkband-more"):]
    assert '<a href="/update">업데이트 화면</a>' in more and "bin/install" in more and "/update" not in b[:b.index("sinkband-more")]
    _set_state("token")
    assert "/update" not in teamver.band("/issues")
    _set_state("behind", server="5.40")
    try:
        config.set_request_base(helpers.RELAY_PREFIX)                    # 도메인으로 연 창 — 링크가 접두를 품는다
        assert f'href="{helpers.RELAY_PREFIX}/update"' in teamver.band("/issues")
    finally:
        config.set_request_base(None)


def test_band_empty_without_team_url(monkeypatch):
    monkeypatch.setattr(teamapi, "url", lambda: "")

    def boom(conn):
        raise AssertionError("주소가 비면 DB 를 읽지 않는다")

    monkeypatch.setattr(teamver, "state", boom)
    assert teamver.band("/issues") == ""


def test_band_empty_on_exception(monkeypatch):
    monkeypatch.setattr(teamapi, "url", lambda: "https://t.example")

    def boom(conn):
        raise RuntimeError("x")

    monkeypatch.setattr(teamver, "state", boom)
    assert teamver.band("/issues") == ""


# ── 팀 갈래의 띠(이슈 #20574) ─────────────────────────────────────────

@pytest.fixture
def team_ins(tmp_path, monkeypatch):
    """팀 갈래 공개 설치 r95 — 배포 자리의 release.json 과 설치 기록(`team`)을 임시로 깐다. 띠는 저장값만 읽으니 망·git 에 닿으면 넘어진다."""
    home = tmp_path / "wdhome"
    home.mkdir()
    monkeypatch.setenv("WATCHDOG_HOME", str(home))
    dst = tmp_path / "deploy"
    dst.mkdir()
    monkeypatch.setattr(config, "DEPLOY_DIR", str(dst))
    (dst / "release.json").write_text(json.dumps({"number": 95, "compat": 1, "source": "a" * 40, "published": "2026-12-10"}), encoding="utf-8")
    (home / "install.json").write_text(json.dumps({"src": "/x/my clone", "channel": "team"}), encoding="utf-8")

    def boom(*a, **k):
        raise AssertionError("띠가 망·공개 클론 git 에 닿았다")
    monkeypatch.setattr(updateinfo, "_fetch", boom)
    monkeypatch.setattr(updateinfo, "_git", boom)
    monkeypatch.setattr(teamapi, "url", lambda: "https://t.example")
    _mine(monkeypatch, 5, 95)
    deploymark.reset_for_tests()
    yield home
    deploymark.reset_for_tests()


def _team_check(latest=97, *, server="ok", take="ok", own=None, error=""):
    """`check.json` 의 팀 칸 — `take` 는 팀 버전이 이 관제소보다 높을 때만 뜻이 있다."""
    updateinfo._write_check({"channel": "team", "latest": latest, "notes": None, "at": "2026-12-21T09:00:00+09:00", "error": error,
                             "ok_at": "2026-12-21T09:00:00+09:00",
                             "team": {"commit": "b" * 40, "own": own if own is not None else latest, "known_at": "2026-12-21T09:00:00+09:00",
                                      "server": server, "server_error": error if server == "down" else "", "take": take, "take_error": "",
                                      "public_commit": "c" * 40 if take == "mismatch" else ""}})


def test_team_band_receivable_is_a_light_chip_linked_to_update(team_ins):
    """받을 수 있는 셋(new·early·srvoff-new)은 옅은 칩 「팀 버전 r97 — 업데이트」 — 서버가 아직 안 도는 버전이어도, 서버에 안 닿아도 같다."""
    for kw in ({}, {"own": 96}, {"server": "down", "error": "팀 서버가 제때 답하지 않았다"}):
        _team_check(**kw)
        b = teamver.band("/issues")
        assert 'class="stalechip on-bar"' in b and '<span class="msr" aria-hidden="true">deployed_code_update</span>' in b, kw
        assert '<a href="/update">팀 버전 r97 — 업데이트</a>' in b, kw
        assert "cd &#x27;/x/my clone&#x27; &amp;&amp; bin/install --update" in b and "git pull" not in b, kw


def test_team_band_blocked_names_the_stop_and_keeps_reason_and_command(team_ins):
    """426 은 짙은 띠다 — 둘째 줄이 못 받는 쪽이어도 띠 글은 같고(고칠 길은 화면이 말한다), 까닭과 명령은 펼친 줄에 그대로다."""
    _team_check()
    _set_state("blocked")
    b = teamver.band("/issues")
    assert 'class="sinkband" role="alert"' in b and '<a href="/update">팀 이슈 맞추기가 멈췄다 — 업데이트</a>' in b
    more = b[b.index("sinkband-more"):]
    assert "최저 호환 6" in more and "bin/install --update" in more and "git pull" not in more
    _team_check(take="missing")
    assert "팀 이슈 맞추기가 멈췄다 — 업데이트" in teamver.band("/issues")


def test_team_band_token_goes_to_update_screen_with_portal_reason(team_ins):
    """토큰 폐기는 서버 답(401)이 낸 것이든 저장된 링크 상태든 「다시 잇기」, 링크는 /update(결정 17), 까닭은 포털 안내 그대로다."""
    _team_check(server="token", take="")
    b = teamver.band("/issues")
    assert 'class="sinkband" role="alert"' in b and '<a href="/update">팀 연결이 끊겼다 — 다시 잇기</a>' in b
    assert "https://t.example/token" in b and teamapi.token_file() in b
    _team_check(server="down", take="ok")
    _set_state("token")
    assert "팀 연결이 끊겼다 — 다시 잇기" in teamver.band("/issues")
    _team_check()                                                        # 확인이 통한 뒤에 폐기됐어도 바로 말한다
    assert "팀 연결이 끊겼다 — 다시 잇기" in teamver.band("/issues")
    _set_state("ok")                                                     # 200 을 받으면 observe 가 풀고 띠도 돌아온다
    assert "다시 잇기" not in teamver.band("/issues")


@pytest.mark.parametrize("take, why", [("missing", "공개 저장소에 그 발행이 없다"),
                                       ("mismatch", "공개 저장소의 r97 이 팀 서버가 알려 준 커밋과 다르다")])
def test_team_band_unreceivable_is_a_red_chip(team_ins, take, why):
    _team_check(take=take)
    b = teamver.band("/issues")
    assert 'class="sinkband" role="status"' in b and '<a href="/update">팀 버전 r97 을 받을 수 없다</a>' in b and why in b
    assert "bin/install" not in b


@pytest.mark.parametrize("kw, link", [
    ({"latest": 95, "take": ""}, "ok"),                                  # same
    ({"latest": 95, "take": "", "server": "down"}, "ok"),                # srvoff
    ({"latest": 94, "take": ""}, "ok"),                                  # ahead
    ({"take": "down"}, "ok"), ({"take": "down", "server": "down"}, "ok"),     # ghoff·bothoff — 기다리면 된다
    ({"latest": 95, "take": ""}, "behind"),                              # 팀 갈래는 뒤처짐을 띠로 말하지 않는다(버전 칸이 맡는다)
    ({"latest": None, "server": "none", "take": ""}, "ok")])             # unknown
def test_team_band_silent_when_nothing_to_do(team_ins, kw, link):
    _team_check(**{"latest": 97, **kw})
    _set_state(link)
    assert teamver.band("/issues") == ""


def test_team_band_not_stood_on_the_update_screen(team_ins):
    """업데이트 화면은 머리 한 줄이 같은 말을 한다(결정 16) — 팀 버전·연결 띠를 안 세운다. 다른 화면은 그대로 선다."""
    for kw, link in (({}, "ok"), ({}, "blocked"), ({"server": "token", "take": ""}, "ok"), ({"take": "missing"}, "ok")):
        _team_check(**kw)
        _set_state(link)
        assert teamver.band("/issues") and teamver.band("/update") == "", (kw, link)


def test_team_band_after_leave_and_without_url_stays_silent(team_ins, monkeypatch):
    _team_check()
    assert teamver.band("/issues")
    c = tracker.connect()
    try:
        tracker.setting_set(c, "team.state", "left")
    finally:
        c.close()
    assert teamver.band("/issues") == ""
    monkeypatch.setattr(teamapi, "url", lambda: "")
    assert teamver.band("/issues") == ""


def test_public_install_with_team_url_keeps_the_old_band(team_ins):
    """공개 갈래(기록이 public)는 팀 서버 주소가 있어도 옛 띠 — 글자 하나까지 같다."""
    (team_ins / "install.json").write_text(json.dumps({"src": "/x/my clone", "channel": "public"}), encoding="utf-8")
    _team_check()
    assert teamver.band("/issues") == ""
    _set_state("behind", server="5.96")
    b = teamver.band("/issues")
    assert "새 버전 r96 — 갱신" in b and "git pull --ff-only &amp;&amp; bin/install --update" in b
    assert "새 버전 r96 — 갱신" in teamver.band("/update")              # 공개 갈래는 업데이트 화면에서도 옛 띠 그대로


def test_update_cmd_by_channel(team_ins):
    """팀 갈래는 클론을 맞출 필요가 없다(실행기가 한다) — `bin/install --update` 한 줄. 공개는 지금 글 그대로."""
    assert teamver._update_cmd() == "cd '/x/my clone' && bin/install --update"
    (team_ins / "install.json").write_text(json.dumps({"src": "/x/my clone", "channel": "public"}), encoding="utf-8")
    assert teamver._update_cmd() == "cd '/x/my clone' && git pull --ff-only && bin/install --update"
    (team_ins / "install.json").unlink()
    assert teamver._update_cmd() == "공개 클론에서 git pull --ff-only && bin/install --update"


# ── 새 칸 싣기 판정·연결 ─────────────────────────────────────────────

def test_server_at_least(monkeypatch):
    _mine(monkeypatch, 5, 7)
    assert teamver.server_at_least(1) is False
    teamver.observe(200, {H: "5.40"}, {})
    assert teamver.server_at_least(5) is True and teamver.server_at_least(6) is False


def test_console_plugs_band_source():
    import console  # noqa: F401
    import ui
    assert ui._BAND_SOURCE is teamver.band


def test_call_observes_via_send(monkeypatch):
    team_fixture.FakeApi(monkeypatch, observe=True).on("GET", "/changes", 426, {"error": "upgrade_required"})
    code, _body, _h = teamapi.call("GET", "/changes")
    assert code == 426 and _state()["state"] == "blocked"


def test_headers_carry_my_version(monkeypatch):
    _mine(monkeypatch, 3, 12)
    assert teamver.headers() == {"X-Watchdog-Version": "3.12"} and teamapi.version_header() == "3.12"
