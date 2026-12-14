"""종류별 받는 방식(이슈 #1236) — 사람이 종류마다 배너·소리·낮 묶음·끔을 고른다(개인 모드만).

설정 `notify.deliver` 가 없으면 옛 분류(음소거=끔, 통지 보류=낮 묶음, 나머지는 중요도대로)를 그대로 읽어야
한다 — 이 판을 깔았다고 아무도 손대지 않은 사람의 폰이 달라지면 안 된다."""
import pytest

import notify
import tracker
from helpers import capture_notes


@pytest.fixture
def sent(monkeypatch):
    return capture_notes(monkeypatch)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


BASE = {"quiet_from": "22:00", "quiet_to": "07:30", "min_prio": 1, "mute_kinds": (),
        "phone_notice": "hold", "digest_at": ("12:00", "18:00"), "deliver": {}}


# ── deliver_of: 명시 > 음소거 > 계정 종류 > 갈래 ─────────────────────────────

def test_deliver_of_defaults_follow_the_lane():
    assert notify.deliver_of("merge", BASE) == "inbox"             # 기록 갈래 — 공장값 알림함만(`phone_notice` 는 안 읽는다)
    assert notify.deliver_of("decision", BASE) == "sound"          # 답 필요 갈래
    assert notify.deliver_of("merge", dict(BASE, phone_notice="send")) == "inbox"
    assert notify.deliver_of("batch", dict(BASE, mute_kinds=("batch",))) == "off"
    assert notify.deliver_of("merge", dict(BASE, mute_kinds=("merge",))) == "off"   # 음소거가 갈래를 이긴다
    assert notify.deliver_of("acct_switch", BASE) == "digest"      # 계정 종류만 옛 `phone_notice` 판정
    assert notify.deliver_of("acct_switch", dict(BASE, phone_notice="send")) == ""


def test_deliver_of_explicit_setting_wins():
    p = dict(BASE, mute_kinds=("batch",), deliver={"batch": "banner", "merge": "sound", "spawn": "digest"})
    assert notify.deliver_of("batch", p) == "banner"               # 옛 음소거를 이긴다
    assert notify.deliver_of("merge", p) == "sound"                # 통지 보류를 이긴다
    assert notify.deliver_of("spawn", p) == "digest"               # 요구도 낮 묶음으로 돌릴 수 있다


def test_deliver_of_tolerates_a_partial_pref():
    assert notify.deliver_of("merge", {}) == "inbox"               # load_pref 기본과 같다
    assert notify.deliver_of("decision", {"deliver": None}) == "sound"
    assert notify.deliver_of("acct_switch", {}) == "digest"


def test_parse_deliver_drops_unknown_kinds_modes_and_digest_self():
    raw = "spawn=digest, merge = banner,장난=off,batch=loud,notice_digest=digest,quiet_digest=off,,x,ci="
    assert notify.parse_deliver(raw) == {"spawn": "digest", "merge": "banner"}
    assert notify.parse_deliver("") == {} and notify.parse_deliver(None) == {}


def test_load_pref_exposes_deliver(conn):
    assert notify.load_pref(conn)["deliver"] == {}
    tracker.setting_set(conn, "notify.deliver", "spawn=digest,merge=off,bad=banner")
    assert notify.load_pref(conn)["deliver"] == {"spawn": "digest", "merge": "off"}


# ── emit_detail 개인 갈래 ───────────────────────────────────────────────────

def _rows(conn):
    return [tuple(r) for r in conn.execute("SELECT kind,prio,gate FROM notification ORDER BY id")]


def test_off_is_gated_as_mute(conn, sent):
    tracker.setting_set(conn, "notify.deliver", "decision=off")
    assert notify.emit_detail("decision", "결정", prio=5, now="2026-10-21T10:00:00", conn=conn) == (False, "mute")
    assert sent == [] and _rows(conn) == [("decision", 5, "mute")]


def test_digest_holds_a_demand_kind(conn, sent):
    tracker.setting_set(conn, "notify.deliver", "spawn=digest")
    assert notify.emit_detail("spawn", "발사", issue_id=7, now="2026-10-21T10:00:00", conn=conn) == (False, "notice")
    assert sent == [] and _rows(conn) == [("spawn", 3, "notice")]


def test_banner_and_sound_change_only_the_sent_prio(conn, sent):
    tracker.setting_set(conn, "notify.deliver", "merge=banner,decision=sound")
    assert notify.emit_detail("merge", "머지", prio=3, now="2026-10-21T10:00:00", conn=conn) == (True, "")
    assert notify.emit_detail("decision", "결정", prio=4, now="2026-10-21T10:00:00", conn=conn) == (True, "")
    assert [n["prio"] for n in sent] == [4, 3]
    assert _rows(conn) == [("merge", 3, ""), ("decision", 4, "")]      # 원장 행은 호출부의 중요도 그대로


def test_quiet_piercing_uses_the_original_prio(conn, sent):
    """「소리」로 고른 긴급(5)은 여전히 조용시간을 뚫고, 「배너」로 고른 보통(3)은 못 뚫는다."""
    tracker.setting_set(conn, "notify.deliver", "launch_blocked=sound,next_round=banner")
    assert notify.emit_detail("launch_blocked", "급함", prio=5, now="2026-10-21T23:00:00", conn=conn) == (True, "")
    assert notify.emit_detail("next_round", "판", prio=3, now="2026-10-21T23:00:00", conn=conn) == (False, "quiet")
    assert [n["prio"] for n in sent] == [3]


def test_explicit_banner_beats_old_mute(conn, sent):
    tracker.setting_set(conn, "notify.mute_kinds", "batch")
    tracker.setting_set(conn, "notify.deliver", "batch=banner")
    assert notify.emit_detail("batch", "배치", now="2026-10-21T10:00:00", conn=conn) == (True, "")
    assert sent[0]["prio"] == 4


@pytest.mark.parametrize("kind,prio,at,pref,expect_gate,expect_prio", [
    ("merge", 3, "10:00", {}, "lane", None),                       # 기록 갈래 공장값은 알림함만(#20415 판 2)
    ("merge", 3, "10:00", {"notify.phone_notice": "send"}, "", 3),
    ("batch", 3, "10:00", {"notify.mute_kinds": "batch"}, "mute", None),
    ("decision", 4, "23:00", {}, "quiet", None),
    ("decision", 5, "23:00", {}, "", 5),
    ("chain_done", 3, "23:00", {}, "lane", None),                  # 알림함만이 조용시간보다 앞이다(밤사이 묶음이 안 끌어온다)
    ("decision", 2, "10:00", {"notify.min_prio": "3"}, "minprio", None),
])
def test_no_deliver_setting_follows_the_lane_default(conn, sent, kind, prio, at, pref, expect_gate, expect_prio):
    for k, v in pref.items():
        tracker.setting_set(conn, k, v)
    ok, gate = notify.emit_detail(kind, "t", prio=prio, now=f"2026-10-21T{at}:00", conn=conn)
    assert gate == expect_gate
    assert [n["prio"] for n in sent] == ([] if expect_prio is None else [expect_prio])


# ── 세션 리포트 두 종류·제목의 이슈 ─────────────────────────────────────────

def test_report_kinds_are_known_demands():
    for k in ("report_done", "report_ask"):
        assert k in notify.KINDS and not notify.is_notice(k)
    assert notify.deliver_of("report_ask", BASE) == "sound"        # 답 필요
    assert notify.deliver_of("report_done", BASE) == "quiet"       # 결과
    assert notify.CLI_KINDS == {"": "other", "done": "report_done", "ask": "report_ask"}


@pytest.mark.parametrize("title,expect", [
    ("#1226 단말 공통코드 리포트", 1226), ("  #7 짧은", 7), ("#12", 12),
    ("리포트 #1226", None), ("[#1226] 커밋 꼴", None), ("#0 영", None), ("#abc", None), ("", None), (None, None),
])
def test_issue_from_title(title, expect):
    assert notify.issue_from_title(title) == expect


def test_report_ask_folds_into_a_same_issue_decision(conn, sent):
    notify.emit_detail("decision", "결정", issue_id=7, prio=4, now="2026-10-21T10:00:00", conn=conn)
    assert notify.emit_detail("report_ask", "#7 봐 달라", issue_id=7, prio=3,
                              now="2026-10-21T10:02:00", conn=conn) == (True, "burst")
    assert len(sent) == 1


@pytest.mark.parametrize("kind", ["report_done", "report_ask"])
def test_report_kinds_without_issue_key_on_url(conn, sent, kind):
    notify.emit_detail(kind, "리포트", url="https://x/r/1", now="2026-10-21T10:00:00", conn=conn)
    assert notify.emit_detail(kind, "또", url="https://x/r/1", now="2026-10-21T10:01:00", conn=conn) == (True, "burst")
    assert notify.emit_detail(kind, "다른", url="https://x/r/2", now="2026-10-21T10:01:00", conn=conn) == (True, "")


def test_cli_target_personal_reads_kind_and_title_issue():
    assert notify.cli_target("done", None, "#1226 끝") == ("report_done", 1226)
    assert notify.cli_target("ask", 7, "#1226 끝") == ("report_ask", 7)
    assert notify.cli_target("", None, "링크") == ("other", None)


def test_report_done_does_not_swallow_a_following_report_ask(conn, sent):
    """스킬 흐름: 리포트 링크(완료) 뒤 몇 초 만에 같은 이슈의 「봐 달라」 — 완료 소식이 할 일을 접으면 안 된다."""
    assert notify.emit_detail("report_done", "#7 끝", issue_id=7, prio=3,
                              now="2026-10-21T10:00:00", conn=conn) == (True, "")
    assert notify.emit_detail("report_ask", "#7 봐 달라", issue_id=7, prio=3,
                              now="2026-10-21T10:00:05", conn=conn) == (True, "")
    # 완료 리포트끼리는 여전히 접힌다
    assert notify.emit_detail("report_done", "#7 또 끝", issue_id=7, prio=3,
                              now="2026-10-21T10:01:00", conn=conn) == (True, "burst")
    assert [n["kind"] for n in sent] == ["report_done", "report_ask"]


def test_banner_keeps_an_urgent_prio(conn, sent):
    tracker.setting_set(conn, "notify.deliver", "watch_fail=banner,merge_fail=banner")
    notify.emit_detail("watch_fail", "장애", prio=5, now="2026-10-21T10:00:00", conn=conn)
    notify.emit_detail("merge_fail", "실패", prio=3, issue_id=2, now="2026-10-21T10:00:00", conn=conn)
    assert [n["prio"] for n in sent] == [5, 4]
