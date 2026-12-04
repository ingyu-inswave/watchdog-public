"""#914 Task 6 — 관리인 요약(spec 7절)·마무리·만료."""
import json
import urllib.parse

import pytest

import batch
import config
import notify
import steward
import tracker
from helpers import new_issue

OPENED = "2026-10-06T09:00:00"


@pytest.fixture(autouse=True)
def _clean_src():
    """스레드 출처는 프로세스에 남는다 — 테스트 사이에 새지 않게 앞뒤로 지운다."""
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture
def emitted(monkeypatch):
    sent = []

    def fake(kind, title, **kw):
        sent.append((kind, title, kw))
        return True, ""
    monkeypatch.setattr(notify, "emit_detail", fake)
    return sent


def _log(conn, iid, text, kind="steward", at="2026-10-06T09:10:00"):
    """시각을 고정한 로그 한 줄 — 실행권이 열린 09:00 뒤다."""
    conn.execute("INSERT INTO issue_log(issue_id, at, text, src_kind, src_detail,"
                 " src_session) VALUES (?,?,?,?,?,?)", (iid, at, text, kind, "", ""))
    conn.commit()


# ── digest — 로그를 센 값 ──────────────────────────────────────────────────

def test_digest_counts_the_logs_not_the_session(conn):
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    _log(conn, a, "[정리자 승인] 근거 — launched · x")
    _log(conn, b, "[정리자 승인] 근거 — 대기 — 자리 없음")
    _log(conn, b, "[정리자] 사람 몫 — 고객 확인이 필요하다 (권고: 내가)")
    _log(conn, a, "[정리자 승인] 흉내", kind="cli")
    _log(conn, a, "[정리자 거절] 승인 — 크기 L", kind="cli")
    _log(conn, a, "[정리자 승인] 앞 회차", at="2026-10-06T08:00:00")
    tracker.setting_set(conn, "steward.mode_seen", "run")
    d = steward.digest(conn, OPENED)
    assert d["counts"] == {"승인": 2, "사람 몫": 1}
    assert d["rejected"] == 1
    assert d["title"] == "🗂 이슈 정리자 — 사람 몫 1건"
    assert f"#{b} 나 — 고객 확인이 필요하다 (권고: 내가)" in d["body"]
    assert "모드: 실행" in d["body"] and "정책 거절 1건" in d["body"]
    assert d["send"] is True


# spec 5.3 의 로그 문구 그대로 — 상수가 아니라 글자로 적어야 상수의 오타가 잡힌다.
HEAD_CASES = [
    ("[정리자 승인] 근거 — launched · x", "승인"),
    ("[정리자 닫음] 중복 #3 — 같은 일", "닫음"),
    ("[정리자 병합] #1,#2 — 같은 일 쪼갬", "병합"),
    ("[정리자 선행] #3 뒤 — b 결과가 전제", "선행"),
    ("[정리자 미룸] 매뉴얼 정리", "미룸"),
    ("[정리자] 사람 몫 — 고객 확인 (권고: me)", "사람 몫"),
    ("[정리자] 크기 M", "크기"),
    ("[정리자 제안] 승인 — 근거", "제안"),
]


@pytest.mark.parametrize("text,label", HEAD_CASES, ids=[
    "launch", "close", "merge", "dep", "defer", "human", "size", "suggest"])
def test_each_effect_line_is_counted_under_its_own_label(conn, text, label):
    _log(conn, new_issue(conn, "가"), text)
    assert steward.digest(conn, OPENED)["counts"] == {label: 1}


def test_every_head_the_module_names_has_a_summary_label():
    """줄머리 상수를 하나 더하고 요약 표에 안 올리면 그 줄이 조용히 0건으로 셈해진다."""
    named = {v for k, v in vars(steward).items() if k.startswith("HEAD_")}
    assert {head for head, _label in steward.SUMMARY_HEADS} == named


def test_lines_outside_the_vocabulary_are_not_counted(conn):
    a = new_issue(conn, "가")
    _log(conn, a, "[정리자 잡담] 어휘에 없는 줄머리")
    _log(conn, a, "정리자 승인 — 줄머리 괄호가 없다")
    _log(conn, a, "메모 [정리자 승인] 중간에 낀 머리")
    _log(conn, a, "[결정 필요] 다른 갈래의 줄")
    assert steward.digest(conn, OPENED)["counts"] == {}


def test_the_window_opens_at_the_lease_second(conn):
    a = new_issue(conn, "가")
    _log(conn, a, "[정리자 승인] 앞 회차 끝", at="2026-10-06T08:59:59")
    _log(conn, a, "[정리자 승인] 실행권이 열린 그 초", at=OPENED)
    assert steward.digest(conn, OPENED)["counts"] == {"승인": 1}


def test_the_action_line_lists_counts_in_vocabulary_order(conn):
    """같은 로그면 같은 글이다 — 센 순서가 아니라 어휘 순서(승인 → … → 제안)로 적는다."""
    a = new_issue(conn, "가")
    _log(conn, a, "[정리자] 크기 M")
    _log(conn, a, "[정리자] 사람 몫 — 고객 확인 (권고: me)")
    _log(conn, a, "[정리자 승인] 근거 — launched · x")
    tracker.setting_set(conn, "steward.mode_seen", "run")
    assert "행동: 승인 1 · 사람 몫 1 · 크기 1" in steward.digest(conn, OPENED)["body"]


def test_run_mode_without_a_human_share_sends_nothing(conn):
    a = new_issue(conn, "가")
    _log(conn, a, "[정리자 승인] 근거 — launched · x")
    tracker.setting_set(conn, "steward.mode_seen", "run")
    d = steward.digest(conn, OPENED)
    assert d["send"] is False and d["title"] == "🗂 이슈 정리자 — 사람 몫 0건"


def test_suggest_mode_always_sends_and_lists_each_suggestion(conn):
    tracker.setting_set(conn, "steward.mode_seen", "suggest")
    assert steward.digest(conn, OPENED)["send"] is True            # 0건이어도 보낸다
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    _log(conn, a, "[정리자 제안] 승인 — 혼자 끝낼 S")
    _log(conn, b, "[정리자 제안] 닫기(중복 #3) — 같은 일")
    d = steward.digest(conn, OPENED)
    assert d["title"] == "🗂 이슈 정리자 제안 — 2건"
    assert f"#{a} 가 — 승인 — 혼자 끝낼 S" in d["body"]
    assert f"#{b} 나 — 닫기(중복 #3) — 같은 일" in d["body"]


def test_an_expired_round_always_sends(conn):
    tracker.setting_set(conn, "steward.mode_seen", "run")
    d = steward.digest(conn, OPENED, expired=True)
    assert d["send"] is True and "마무리 없이 끝났다" in d["body"]


@pytest.mark.parametrize("mode,tag", [("run", steward.TAG_HUMAN),
                                      ("suggest", steward.TAG_SUGGEST)], ids=["run", "suggest"])
def test_digest_link_lands_on_exactly_the_tag(conn, mode, tag):
    """Review Focus 5 — 폰에서 누르는 링크가 그 태그만 거른다."""
    tracker.setting_set(conn, "steward.mode_seen", mode)
    d = steward.digest(conn, OPENED)
    base, _sep, q = d["url"].partition("/issues?tag=")
    assert base == config.OPS_SVC_BASE and "%" in q
    assert urllib.parse.parse_qs("tag=" + q)["tag"] == [tag]     # 콘솔이 쿼리를 읽는 그 방식
    hit = new_issue(conn, "그 태그", tags=f"관제소,{tag}")
    new_issue(conn, "비슷한 태그", tags=f"{tag}들")
    new_issue(conn, "앞부분만", tags="관리인")
    assert [r["id"] for r in tracker.list_issues(conn, tag=tag)] == [hit]


# ── finish — done ─────────────────────────────────────────────────────────

def test_finish_notifies_once_saves_the_digest_and_closes_the_lease(conn, emitted):
    steward.open_lease(conn, OPENED)
    a = new_issue(conn, "가")
    _log(conn, a, "[정리자 제안] 승인 — 근거")
    line = steward.finish(conn)
    assert line == "🗂 이슈 정리자 제안 — 1건 — 알림 보냄"
    assert [(k, t, kw["dedup"]) for k, t, kw in emitted] == [
        ("steward", "🗂 이슈 정리자 제안 — 1건", f"steward-{OPENED}")]
    kw = emitted[0][2]
    assert kw["prio"] == 3                                  # 긴급(조용시간을 뚫는 값)이 아니다
    assert kw["url"].startswith(f"{config.OPS_SVC_BASE}/issues?tag=")
    assert f"#{a} 가 — 승인 — 근거" in kw["body"]
    saved = json.loads(tracker.setting_get(conn, "steward.last_digest"))
    assert saved["opened"] == OPENED and saved["sent"] is True
    assert saved["title"] == "🗂 이슈 정리자 제안 — 1건" and f"#{a} 가 — 승인 — 근거" in saved["body"]
    assert steward.lease_state(conn, "2026-10-06T09:41:00")["open"] is False


def test_run_mode_finish_with_no_human_share_keeps_the_digest_but_tells_nobody(conn, emitted):
    tracker.setting_set(conn, "steward.mode", "run")
    steward.open_lease(conn, OPENED)
    _log(conn, new_issue(conn, "가"), "[정리자 승인] 근거 — launched · x")
    line = steward.finish(conn)
    assert line == "🗂 이슈 정리자 — 사람 몫 0건 — 알림 없음(사람 몫 0건)"
    assert emitted == []
    saved = json.loads(tracker.setting_get(conn, "steward.last_digest"))
    assert saved["sent"] is False and saved["opened"] == OPENED and "승인 1" in saved["body"]
    assert steward.lease_state(conn, "2026-10-06T09:41:00")["open"] is False


@pytest.mark.parametrize("gate,shown", [("mute", "게이트:mute"), ("", "발송 실패")], ids=["gated", "failed"])
def test_finish_does_not_claim_a_notification_that_did_not_go_out(conn, monkeypatch, gate, shown):
    """`emit_detail` 은 게이트에 막히거나 발행이 실패하면 (False, 사유) 를 돌려준다 — 보냈다고 쓰면 거짓이다.
    알림이 안 나가도 회차는 닫힌다."""
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: (False, gate))
    steward.open_lease(conn, OPENED)
    assert steward.finish(conn) == f"🗂 이슈 정리자 제안 — 0건 — 알림 안 나감({shown})"
    assert json.loads(tracker.setting_get(conn, "steward.last_digest"))["sent"] is False
    assert steward.lease_state(conn, "2026-10-06T09:41:00")["open"] is False


# ── expire — done 없이 만료 ───────────────────────────────────────────────

def test_expire_clears_only_an_expired_lease(conn, emitted):
    steward.open_lease(conn, OPENED)
    assert steward.expire(conn, "2026-10-06T10:00:00") == ""
    assert emitted == []
    assert steward.expire(conn, "2026-10-06T11:00:00") == "🗂 이슈 정리자 제안 — 0건"
    assert "마무리 없이 끝났다" in emitted[0][2]["body"]
    assert steward.lease_state(conn, "2026-10-06T11:00:00")["expired"] is False
    assert steward.expire(conn, "2026-10-06T11:10:00") == ""        # 한 번만
    assert len(emitted) == 1


def test_opening_a_lease_flushes_the_old_expired_round_first(conn, emitted):
    steward.open_lease(conn, OPENED)
    _ok, line = steward.open_lease(conn, "2026-10-06T13:00:00")
    assert len(emitted) == 1 and emitted[0][2]["dedup"] == f"steward-{OPENED}"
    assert "앞 회차 정리" in line
    assert steward.lease_state(conn, "2026-10-06T13:30:00")["open"] is True


def test_the_flush_reports_the_old_round_in_the_old_mode(conn, emitted):
    """옛 회차는 옛 모드로 요약한다 — 새 모드를 찍기(`mode_seen`) 전에 치워야 한다(계획 P8·P5)."""
    steward.open_lease(conn, OPENED)                        # 설정 기본(제안)으로 연 회차
    tracker.setting_set(conn, "steward.mode", "run")        # 그 뒤 사람이 실행으로 바꿨다
    steward.open_lease(conn, "2026-10-06T13:00:00")
    assert [t for _k, t, _kw in emitted] == ["🗂 이슈 정리자 제안 — 0건"]
    assert steward.round_mode(conn) == "run"


def test_the_batch_tick_expires_a_forgotten_round(conn, emitted):
    steward.open_lease(conn, OPENED)
    assert batch.steward_expire("2026-10-06T10:00:00") == (0, "")
    assert batch.steward_expire("2026-10-06T11:30:00") == (1, "🗂 이슈 정리자 제안 — 0건")
