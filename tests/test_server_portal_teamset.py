"""포털 `/settings` 맨 위 「팀원 관제소 설정」 목록(이슈 #20575 작업 8, 시안 3절·판단 19·20·21·26·27·32·37).

서버는 같은 프로세스의 스레드다(`test_server_portal.Running`). 시계는 `tracker._now` 를 2026-12-21 09:00 에 못 박는다 —
`updated`·`last_used`·`cs_seen` 의 글 비교와 「올해면 월-일, 지난해면 연도까지」가 이 시계를 쓴다."""
import datetime
import re

import pytest

import sitecfg
import tracker
from server import conntoken, console_settings as cs, journal, people_srv, portal, relay, settings
from test_server_portal import Running

NOW = "2026-12-21T09:00:00"


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setattr(tracker, "_now", lambda: NOW)
    r = Running()
    yield r
    r.close()


def hang(run, key, value, mode="default", *, label="", shown="", note="", by="alice", updated="2026-12-19T09:22:00"):
    """걸린 칸 한 줄을 일지와 함께 쓴다 → 일지 순번은 중요하지 않아 안 돌려준다."""
    uid = run.conn.execute("SELECT id FROM user WHERE github_login=?", (by,)).fetchone()[0]
    with portal.db.tx(run.conn):
        cs.put(run.conn, journal.Journal(run.conn, user_id=uid, login=by, via="web"), key, value, mode,
               label=label, shown=shown, note=note)
        run.conn.execute("UPDATE console_setting SET updated=? WHERE key=?", (updated, key))


def token(run, uid, label, *, last_used="", cs_seen=""):
    tid, _ = conntoken.issue(run.conn, uid, label)
    with portal.db.tx(run.conn):
        run.conn.execute("UPDATE conn_token SET last_used=?, cs_seen=? WHERE id=?", (last_used, cs_seen, tid))
    return tid


def link_console(run, monkeypatch, uid):
    """내 관제소가 도메인으로 이어진 상태 — 스위치 켬 · 허용 · 산 연결."""
    tid = token(run, uid, "타워", last_used=NOW, cs_seen=NOW)
    with portal.db.tx(run.conn):
        settings.put(run.conn, "relay.enabled", "1", journal.Journal(run.conn, user_id=uid, login="alice", via="web"))
    relay.grant(run.conn, uid, tid)
    monkeypatch.setattr(relay.HUB, "info", lambda user_id: {"label": "타워", "since": NOW} if user_id == uid else None)
    relay.enabled(run.conn, fresh=True)


def card(text):
    """맨 위 카드 한 장의 HTML."""
    i = text.index("<h1>팀원 관제소 설정")
    return text[i:text.index("<h2>팀 서버 설정", i)]


def log(run):
    return run.journal()


# ── 머리와 순서 ───────────────────────────────────────────────────────

def test_headings_are_the_mockup_sentences(run):
    text = run.login(run.alice).get("/settings")[2]
    assert "팀 서버와 모든 콘솔이 따르는 값" in text
    assert "각자의 콘솔 설정이다" not in text and "세션 발사 기본값 같은 값" not in text
    assert text.index("<h1>팀원 관제소 설정") < text.index("<h2>팀 서버 설정")        # 목록 카드가 맨 위
    assert "<code>team.label</code>" in text                                 # 있는 다섯 칸은 그대로
    hang(run, "usage.visibility", "admins", label="팀 사용량 · 누가 보나", shown="관리자만")
    assert "<h1>팀원 관제소 설정 <span class=\"meta\">1칸</span></h1>" in run.login(run.alice).get("/settings")[2]


def test_empty_list_says_none_and_offers_my_console(run, monkeypatch):
    text = run.login(run.alice).get("/settings")[2]
    box = card(text)
    assert "건 설정이 없다" in box and "내 관제소 설정에서 건다" in box and "<table" not in box
    assert "칸</span>" not in box                                            # 0칸은 안 적는다
    link_console(run, monkeypatch, run.alice)
    box = card(run.login(run.alice).get("/settings")[2])
    assert "건 설정이 없다" in box and '<a href="/c/alice/settings">내 관제소 설정 열기</a>' in box
    assert "내 관제소 설정에서 건다" not in box


def test_rows_newest_first_with_label_value_mode_and_who(run):
    hang(run, "launch.effort", "high", label="세션 발사 기본값 · effort", shown="effort high", updated="2026-12-18T10:02:00")
    hang(run, "marks.mail", "keeper", "lock", label="화면 마킹 · 찍은 마크가 가는 곳", shown="관제소 담당자에게 저절로 보낸다",
         note="팀원의 마크와 그림을 팀 모두가 본다.", by="bob", updated="2026-12-19T09:22:00")
    text = run.login(run.alice).get("/settings")[2]
    box = card(text)
    rows = box.split("<tr data-key")[1:]
    assert len(rows) == 2
    assert "화면 마킹 · 찍은 마크가 가는 곳" in rows[0] and "세션 발사 기본값 · effort" in rows[1]
    assert '<span class="pill lk">잠금</span>' in rows[0] and "팀 기본값" in rows[1] and "잠금" not in rows[1]
    assert "팀원의 마크와 그림을 팀 모두가 본다." in rows[0] and "관제소 담당자에게 저절로 보낸다" in rows[0]
    assert re.search(r'bob <span class="when">12-19 09:22</span>', rows[0])
    assert re.search(r'alice <span class="when">12-18 10:02</span>', rows[1])
    assert [h for h in re.findall(r"<th(?:\s[^>]*)?>(?:<span[^>]*>)?([^<]*)", box)] == ["칸", "값", "방식", "받은 관제소", "건 사람과 때", "하는 일"]
    assert "<h1>팀원 관제소 설정 <span class=\"meta\">2칸</span></h1>" in text


def test_label_falls_back_to_key_and_shown_to_value_and_long_values_are_clipped(run):
    hang(run, "x.plain", "35")
    hang(run, "x.long", "가" * 80, label="긴 글 · 칸", updated="2026-12-20T00:00:00")
    box = card(run.login(run.alice).get("/settings")[2])
    long_row, plain_row = box.split("<tr data-key")[1:]
    assert "가" * 60 + "…" in long_row and "가" * 61 not in long_row
    assert '<span class="lb">x.plain</span>' in plain_row and ">35<" in plain_row


def test_texts_from_the_console_are_escaped(run):
    hang(run, "x.evil", "<b>1</b>", label="<script>alert(1)</script>", shown="<i>보임</i>", note="<u>메모</u>")
    box = card(run.login(run.alice).get("/settings")[2])
    assert "<script>" not in box and "<i>보임</i>" not in box and "<u>메모</u>" not in box
    assert "&lt;script&gt;" in box and "&lt;i&gt;보임&lt;/i&gt;" in box


def test_time_is_month_day_this_year_and_year_before_that(run):
    hang(run, "a.now", "1", updated="2026-01-05T08:07:00")
    hang(run, "a.old", "1", updated="2025-12-31T23:59:00")
    box = card(run.login(run.alice).get("/settings")[2])
    assert '<span class="when">01-05 08:07</span>' in box and '<span class="when">2025-12-31 23:59</span>' in box


# ── 받은 관제소 ───────────────────────────────────────────────────────

def test_reach_column_counts_consoles_that_called_after_the_change(run):
    token(run, run.alice, "타워", last_used="2026-12-19T10:00:00", cs_seen="2026-12-18T10:00:00")
    token(run, run.bob, "랩탑", last_used="2026-12-18T18:02:00", cs_seen="2026-12-18T10:00:00")
    hang(run, "a.early", "1", updated="2026-12-18T10:02:00")
    hang(run, "a.late", "1", updated="2026-12-19T09:22:00")
    box = card(run.login(run.alice).get("/settings")[2])
    late, early = box.split("<tr data-key")[1:]
    assert re.search(r'<td class="nr">1/2<span class="nl"> 받음</span></td>', late)
    assert re.search(r'<td class="nr">2/2<span class="nl"> 받음</span></td>', early)


def test_reach_with_no_consoles_is_zero_of_zero(run):
    hang(run, "a.k", "1")
    assert '0/0<span class="nl"> 받음</span>' in card(run.login(run.alice).get("/settings")[2])


def test_missing_consoles_get_one_line_each_with_the_reason(run):
    token(run, run.alice, "타워", last_used="2026-12-19T10:00:00", cs_seen="2026-12-18T10:00:00")      # 다 받음
    token(run, run.bob, "랩탑", last_used="2026-12-18T18:02:00", cs_seen="2026-12-18T10:00:00")        # 끊김
    old = people_srv.add(run.conn, "carol")["id"]
    token(run, old, "옛판", last_used="2026-12-18T18:02:00")                                           # 끝점을 모름
    for i, k in enumerate(("a.1", "a.2", "a.3")):
        hang(run, k, "1", updated=f"2026-12-19T09:2{i}:00")
    box = card(run.login(run.alice).get("/settings")[2])
    assert '<p class="meta">bob 3칸 안 받음 · 12-18 18:02 뒤로 끊김</p>' in box
    assert '<p class="meta">carol 3칸 안 받음 · 업데이트해야 받는다</p>' in box
    assert "alice 3칸" not in box and "alice" not in box.split("<table")[0]


def test_console_alive_a_minute_ago_is_not_called_cut_off(run):
    """건 직후 — 1분 전에 부른 관제소는 「끊김」이 아니라 「곧 받는다」다."""
    now = datetime.datetime.fromisoformat(NOW)

    def ago(sec):
        return (now - datetime.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S")
    token(run, run.alice, "타워", last_used=ago(50), cs_seen=ago(9000))
    token(run, run.bob, "랩탑", last_used=ago(7200), cs_seen=ago(9000))
    hang(run, "a.k", "1", updated=ago(10))
    box = card(run.login(run.alice).get("/settings")[2])
    assert '<p class="meta">alice 1칸 안 받음 · 곧 받는다</p>' in box
    assert re.search(r"bob 1칸 안 받음 · [0-9: -]+ 뒤로 끊김</p>", box)


def test_no_missing_line_when_everyone_has_it(run):
    token(run, run.alice, "타워", last_used="2026-12-19T10:00:00", cs_seen="2026-12-18T10:00:00")
    hang(run, "a.k", "1", updated="2026-12-19T09:22:00")
    assert "안 받음" not in run.login(run.alice).get("/settings")[2]


def test_two_consoles_of_one_person_are_told_apart_by_their_label(run):
    token(run, run.bob, "랩탑", last_used="2026-12-18T18:02:00", cs_seen="2026-12-18T10:00:00")
    token(run, run.bob, "집", last_used="2026-12-17T18:02:00", cs_seen="2026-12-17T10:00:00")
    hang(run, "a.k", "1", updated="2026-12-19T09:22:00")
    box = card(run.login(run.alice).get("/settings")[2])
    assert "bob(랩탑) 1칸 안 받음 · 12-18 18:02 뒤로 끊김" in box and "bob(집) 1칸 안 받음 · 12-17 18:02 뒤로 끊김" in box


# ── 바꾸기 ────────────────────────────────────────────────────────────

def test_not_linked_has_no_change_link_and_says_where_to_change(run):
    hang(run, "a.k", "1")
    box = card(run.login(run.alice).get("/settings")[2])
    assert "바꾸기는 내 관제소 설정에서 한다" in box and "바꾸기</a>" not in box and "풀기" in box


def test_linked_change_goes_to_my_console_at_that_key(run, monkeypatch):
    hang(run, "launch.effort", "high", label="세션 발사 기본값 · effort")
    link_console(run, monkeypatch, run.alice)
    box = card(run.login(run.alice).get("/settings")[2])
    assert '<a href="/c/alice/settings?at=launch.effort">바꾸기<span class="sr"> — 세션 발사 기본값 · effort, 내 관제소에서 연다</span></a>' in box
    assert "바꾸기는 내 관제소 설정에서 한다" not in box


# ── 풀기와 다시 걸기 ──────────────────────────────────────────────────

def _theme(run):
    hang(run, "launch.effort", "high", label="세션 발사 기본값 · effort", shown="effort high", note="메모", by="bob")


def test_clear_removes_the_row_writes_one_delete_and_offers_restore(run):
    _theme(run)
    me = run.login(run.alice)
    n = len(log(run))
    code, r, _ = me.post("/settings/console/clear", {"key": "launch.effort"})
    assert code == 303 and r.getheader("Location") == "/settings?cleared=launch.effort"
    assert cs.row(run.conn, "launch.effort") is None
    new = log(run)[n:]
    assert [(x["entity"], x["op"], x["entity_id"], x["by_login"]) for x in new] == [("console_setting", "delete", "launch.effort", "alice")]
    text = me.get("/settings?cleared=launch.effort")[2]
    box = card(text)
    assert "건 설정이 없다" in box
    assert re.search(r'role="status"><span>풀었다 — 세션 발사 기본값 · effort</span>.*다시 걸기</button>', box, re.S)
    assert 'name="key" value="launch.effort"' in box
    assert "풀었다 —" not in me.get("/settings")[2]                             # 떠났다 오면 띠는 없다


def test_restore_puts_back_value_mode_and_texts_from_the_journal_not_the_form(run):
    hang(run, "launch.effort", "high", "lock", label="세션 발사 기본값 · effort", shown="effort high", note="메모", by="bob")
    me = run.login(run.alice)
    me.post("/settings/console/clear", {"key": "launch.effort"})
    n = len(log(run))
    code, r, _ = me.post("/settings/console/restore", {"key": "launch.effort", "value": "low", "mode": "default"})
    assert code == 303 and r.getheader("Location") == "/settings"
    row = cs.row(run.conn, "launch.effort")
    assert (row["value"], row["mode"], row["label"], row["shown"], row["note"], row["by"]) == (
        "high", "lock", "세션 발사 기본값 · effort", "effort high", "메모", "alice")
    new = log(run)[n:]
    assert [(x["op"], x["entity_id"]) for x in new] == [("upsert", "launch.effort")]
    assert "풀었다 —" not in me.get("/settings?cleared=launch.effort")[2]       # 다시 걸었으니 띠는 없다


def test_banner_is_the_last_cleared_one_only(run):
    hang(run, "a.first", "1", label="첫째")
    hang(run, "a.second", "1", label="둘째", updated="2026-12-20T00:00:00")
    me = run.login(run.alice)
    me.post("/settings/console/clear", {"key": "a.first"})
    me.post("/settings/console/clear", {"key": "a.second"})
    assert "풀었다 — 둘째" in me.get("/settings?cleared=a.second")[2]
    assert "풀었다 —" not in me.get("/settings?cleared=a.first")[2]              # 묵은 주소는 아무것도 안 권한다


def test_restore_of_a_stale_banner_does_nothing(run):
    hang(run, "a.first", "1")
    hang(run, "a.second", "1", updated="2026-12-20T00:00:00")
    me = run.login(run.alice)
    me.post("/settings/console/clear", {"key": "a.first"})
    me.post("/settings/console/clear", {"key": "a.second"})
    n = len(log(run))
    assert me.post("/settings/console/restore", {"key": "a.first"})[0] == 303
    assert cs.row(run.conn, "a.first") is None and cs.row(run.conn, "a.second") is None and len(log(run)) == n


def test_restore_without_anything_cleared_does_nothing(run):
    n = len(log(run))
    assert run.login(run.alice).post("/settings/console/restore", {"key": "a.k"})[0] == 303
    assert len(log(run)) == n and cs.rows(run.conn) == []


def test_clear_of_a_key_that_is_already_gone_changes_nothing(run):
    n = len(log(run))
    assert run.login(run.alice).post("/settings/console/clear", {"key": "a.gone"})[0] == 303
    assert len(log(run)) == n


def test_clear_with_a_malformed_key_lands_on_the_error_card(run):
    _theme(run)
    n = len(log(run))
    code, _, text = run.login(run.alice).post("/settings/console/clear", {"key": "Bad Key"})
    assert code == 400 and 'class="card err"' in text and "<h1>팀원 관제소 설정" in text
    assert len(log(run)) == n and cs.row(run.conn, "launch.effort") is not None


# ── 관리자만, CSRF ────────────────────────────────────────────────────

@pytest.mark.parametrize("path", ("/settings/console/clear", "/settings/console/restore"))
def test_only_admins_and_only_with_csrf(run, path):
    people_srv.set_admin(run.conn, run.alice, True)
    _theme(run)
    n = len(log(run))
    bob = run.login(run.bob)
    assert bob.post(path, {"key": "launch.effort"})[0] == 403
    assert bob.get("/settings")[0] == 403
    alice = run.login(run.alice)
    assert alice.post(path, {"key": "launch.effort"}, csrf=False)[0] == 403
    assert run.anon().post(path, {"key": "launch.effort"})[0] in (302, 403)
    assert len(log(run)) == n and cs.row(run.conn, "launch.effort") is not None


def test_a_team_member_never_sees_the_list(run):
    people_srv.set_admin(run.conn, run.alice, True)
    _theme(run)
    text = run.login(run.bob).get("/settings")[2]
    assert "<h1>팀원 관제소 설정" not in text and "세션 발사 기본값 · effort" not in text


def test_forms_carry_the_csrf_token_and_the_buttons_are_named_by_their_row(run):
    _theme(run)
    box = card(run.login(run.alice).get("/settings")[2])
    assert 'action="/settings/console/clear"' in box and 'name="token"' in box
    assert re.search(r'<button type="submit">풀기<span class="sr"> — 세션 발사 기본값 · effort</span></button>', box)


def test_base_path_prefixes_every_link_and_action(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "_now", lambda: NOW)
    site = tmp_path / "s.toml"
    site.write_text('[console]\nbase_path = "/team"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    r = Running(base="/team")
    try:
        hang(r, "launch.effort", "high", label="세션 발사 기본값 · effort")
        link_console(r, monkeypatch, r.alice)
        text = r.login(r.alice).get("/team/settings")[2]
        box = card(text)
        assert 'action="/team/settings/console/clear"' in box and 'href="/team/c/alice/settings?at=launch.effort"' in box
    finally:
        r.close()
