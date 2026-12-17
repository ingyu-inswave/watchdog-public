"""계정 한도 세션 판정 하나(이슈 #20290) — 매트릭스 `specs/2026-12-12-20290-limit-realign.md` 행마다 시험 하나.

시각은 오늘 기준 상대로 잡는다(`D`) — 「지금」은 오늘 01:00 이라 「오늘 00:00 대」 글을 지역 시각 어디서도 같게 잰다."""
import datetime
import json
import os

import pytest

import acctroom
import config
import limitcase
import limitwake
import tracker

TODAY = datetime.date.today()


def D(day, h, m=0):
    """오늘 + `day` 일 `h`:`m` 지역 시각의 epoch 초."""
    return datetime.datetime.combine(TODAY + datetime.timedelta(days=day), datetime.time(h, m)).timestamp()


def iso(epoch):
    return datetime.datetime.fromtimestamp(epoch).astimezone().isoformat()


NOW = D(0, 1)
HIT = D(0, 0, 30)                    # 한도 줄 시각 — 지금 30분 전
T5, T9 = D(0, 5), D(0, 9)            # 오늘 05:00 · 09:00
SEND = "지금 보내는 글은 계정 여유가 생기면 보낸다"
SOON = "10분 안에 관제소가 깨운다"


def A(name, weekly, *, active=False, resets=None, session=None, sresets=None, error=False):
    return {"name": name, "weekly_pct": weekly, "resets_at": iso(resets) if resets else None, "active": active,
            "session_pct": session, "session_resets_at": iso(sresets) if sresets else None, "error": error}


def acct(*rows, switch_pct=90, nxt="", switched_at=0):
    return {"rows": list(rows), "switch_pct": switch_pct, "next": nxt, "switched_at": switched_at}


def run(a, mode="any", *, why="limit", window="weekly", state=None, marked=False, interactive=False, hit_at=HIT,
        resets_text="", floor=90, now=NOW, sid="s1"):
    return limitcase.case(why=why, hit_at=hit_at, resets_text=resets_text, window=window, acct=a, mode=mode,
                          state=state or {"woken": []}, sid=sid, marked=marked, interactive=interactive, floor=floor, now=now)


def fails(n, *, ok=False, at=D(0, 0, 40)):
    return {"woken": [{"sid": "s1", "uuid": f"u{i}", "at": at, "ok": ok} if not ok else {"sid": "s1", "uuid": f"u{i}", "at": at}
                      for i in range(n)]}


# 한도로 선 활성 계정(edge04, 05:00 풀림)과 다른 계정들
def all_limited(active_t=T9, other_t=T5):
    return acct(A("edge04", 100, active=True, resets=active_t), A("edge01", 100, resets=other_t),
                A("edge02", 100, resets=D(9, 0)), switch_pct=90, nxt="")


def switch_off(active_t=T5):
    """자동 전환이 꺼져 있다(스냅숏 `switch_pct` 0) — 다른 계정은 성하다."""
    return acct(A("edge04", 100, active=True, resets=active_t), A("edge01", 20), switch_pct=0, nxt="")


# ---- 행렬 1~3 · 5 : 관제소 몫 -------------------------------------------------------

@pytest.mark.parametrize("mode", ["any", "after_switch"])
def test_case_1_switchable_soon(mode):
    a = acct(A("edge03", 100, active=True, resets=T9), A("edge04", 20), nxt="edge04")
    c = run(a, mode)
    assert (c.owner, c.why, c.soon, c.reason, c.wake_at) == ("console", "limit", True, "auto", None)
    assert c.tail == "곧 깨움" and c.head == f"{SOON}"
    assert c.now_text == "edge03 이번 주 한도 — 관제소가 edge04 로 바꿔 10분 안에 깨운다"


def test_case_2_all_limited_any_earliest_of_all():
    c = run(all_limited(active_t=T9, other_t=T5), "any")
    assert (c.owner, c.soon, c.reason, c.wake_at) == ("console", False, "auto", T5)
    assert c.tail == "05:00 깨움"
    assert c.head == "05:00 에 관제소가 깨운다 · 모든 계정 한도 · edge01 이 먼저 풀린다"
    assert c.now_text == f"모든 계정이 한도 — 05:00 에 edge01 이 풀리면 관제소가 깨운다. {SEND}"


def test_case_2_active_may_be_the_earliest_and_time_shapes():
    c = run(all_limited(active_t=D(1, 15), other_t=D(3, 15)), "any")
    assert c.tail == "내일 15:00 깨움" and "edge04 가 먼저 풀린다" in c.head
    c = run(all_limited(active_t=D(3, 15), other_t=D(4, 15)), "any")
    assert c.tail == f"{(TODAY + datetime.timedelta(days=3)).strftime('%m-%d')} 15:00 깨움"


def test_case_2_unready_account_is_not_a_candidate():
    """오류·재로그인 표시가 있는 다른 계정의 풀림은 깨울 때가 아니다(성한 계정만 본다)."""
    a = acct(A("edge04", 100, active=True, resets=T9), A("edge01", 100, resets=T5, error=True), nxt="")
    assert run(a, "any").wake_at == T9


def test_case_2_next_account_at_limit_is_not_switchable():
    """스냅숏 `next` 가 가리키는 계정도 한도면 「곧」이 아니다 — 모든 계정 한도 갈래이고 깨울 때는 가장 이른 풀림."""
    a = acct(A("edge04", 100, active=True, resets=T9), A("edge01", 100, resets=T5), nxt="edge01")
    c = run(a, "any")
    assert (c.owner, c.soon, c.wake_at, c.tail) == ("console", False, T5, "05:00 깨움")
    assert "모든 계정 한도" in c.head
    gone = acct(A("edge04", 100, active=True, resets=T9), A("edge01", 100, resets=T5), nxt="edge09")
    assert run(gone, "any").wake_at == T5
    reset = acct(A("edge04", 100, active=True, resets=T9), A("edge01", 100, resets=NOW - 60), nxt="edge01")
    assert run(reset, "any").soon       # 초기화가 지난 창은 0 으로 센다 — 바꿀 수 있다


def test_case_3_after_switch_other_account_frees_first():
    c = run(all_limited(active_t=T9, other_t=T5), "after_switch")
    assert (c.owner, c.wake_at, c.reason) == ("console", T5, "auto")
    assert c.head == "05:00 에 관제소가 깨운다 · 모든 계정 한도 · edge01 이 먼저 풀린다"


def test_case_5_switch_off_any_wakes_when_active_frees():
    c = run(switch_off(), "any")
    assert (c.owner, c.wake_at, c.soon, c.reason) == ("console", T5, False, "auto")
    assert c.tail == "05:00 깨움" and c.head == "05:00 에 관제소가 깨운다 · edge04 가 풀린다"
    assert c.now_text == f"edge04 이번 주 한도 — 05:00 에 풀리면 관제소가 깨운다. {SEND}"


def test_case_5_daily_switch_cap_reads_like_switch_off():
    """자동 전환은 켬인데 바꿀 계정이 비고(하루 6번) 다른 계정이 성하다 — 활성 계정이 풀릴 때만 깨운다."""
    a = acct(A("edge04", 100, active=True, resets=T5), A("edge01", 20), switch_pct=90, nxt="")
    c = run(a, "any")
    assert (c.owner, c.wake_at) == ("console", T5) and c.head.endswith("edge04 가 풀린다")


# ---- 행렬 4 · 6 · 7 · 9 · 11 · 12 · 13 · 14 : 사람 몫 -------------------------------

def test_case_4_after_switch_active_frees_first_is_human():
    c = run(all_limited(active_t=T5, other_t=T9), "after_switch")
    assert (c.owner, c.reason, c.wake_at, c.head) == ("human", "no_switch", T5, "")
    assert c.tail == "계정 한도 · 05:00 풀림"
    assert c.now_text == ("edge04 이번 주 한도, 05:00 풀림 — 자동 전환 뒤에만 깨우게 되어 있다. "
                          "계정을 바꾸면 들고 있던 글부터 보낸다")


def test_case_6_after_switch_with_switch_off_is_human():
    c = run(switch_off(), "after_switch")
    assert (c.owner, c.reason, c.wake_at, c.tail) == ("human", "no_switch", T5, "계정 한도 · 05:00 풀림")
    assert "자동 전환 뒤에만 깨우게 되어 있다" in c.now_text


def test_case_7_wake_off_is_human():
    c = run(switch_off(), "off")
    assert (c.owner, c.reason, c.wake_at, c.head) == ("human", "off", T5, "")
    assert c.tail == "계정 한도 · 05:00 풀림"
    assert c.now_text == ("edge04 이번 주 한도, 05:00 풀림 — 자동 깨우기가 꺼져 있다. "
                          "계정을 바꾸면 들고 있던 글부터 보낸다")


def test_case_7_off_wins_over_every_other_branch():
    a = acct(A("edge03", 100, active=True, resets=T9), A("edge04", 20), nxt="edge04")
    assert run(a, "off").owner == "human"


def test_case_8_active_already_has_room_soon():
    a = acct(A("edge04", 40, active=True, session=10), A("edge01", 100, resets=T9), nxt="")
    c = run(a, "any")
    assert (c.owner, c.soon, c.reason, c.tail, c.head) == ("console", True, "auto", "곧 깨움", SOON)
    assert c.now_text == "계정 여유가 생겼다 — 관제소가 10분 안에 깨운다"


def test_case_8_after_switch_with_switch_done_is_soon():
    a = acct(A("edge04", 40, active=True), nxt="", switched_at=D(0, 0, 50))
    assert run(a, "after_switch").soon is True          # 전환(00:50)이 한도 줄(00:30) 뒤다


def test_case_9_room_but_no_switch_after_hit_is_human():
    for sw in (0, D(0, 0, 10)):                          # 전환이 없거나 한도 줄보다 앞서다
        a = acct(A("edge04", 40, active=True), nxt="", switched_at=sw)
        c = run(a, "after_switch")
        assert (c.owner, c.reason, c.tail, c.head) == ("human", "no_switch", "계정 한도 · 지금 보내면 이어 감", "")
        assert c.now_text == "계정 여유가 생겼다 — 자동 전환 뒤에만 깨우게 되어 있다. 지금 보내면 이어 간다"


def test_case_9_room_with_wake_off():
    c = run(acct(A("edge04", 40, active=True), nxt=""), "off")
    assert (c.owner, c.reason, c.tail) == ("human", "off", "계정 한도 · 지금 보내면 이어 감")
    assert c.now_text == "계정 여유가 생겼다 — 자동 깨우기가 꺼져 있다. 지금 보내면 이어 간다"


def test_case_10_one_failure_is_retried_soon():
    a = acct(A("edge04", 40, active=True), nxt="")
    c = run(a, "any", state=fails(1))
    assert (c.owner, c.soon, c.reason, c.tail) == ("console", True, "failed", "곧 깨움")
    assert c.now_text == "계정 여유가 생겼다 — 깨우기가 한 번 실패해 관제소가 10분 안에 다시 깨운다"


def test_case_10_a_success_is_not_a_failure():
    a = acct(A("edge04", 40, active=True), nxt="")
    assert run(a, "any", state=fails(1, ok=True)).reason == "auto"


def test_case_11_daily_cap_all_failed():
    a = acct(A("edge04", 100, active=True, resets=T5), nxt="")
    c = run(a, "any", state=fails(3))
    assert (c.owner, c.reason, c.head, c.soon) == ("human", "cap", "", False)
    assert c.tail == "계정 한도 · 깨우기 3번 실패"
    assert c.now_text == "edge04 이번 주 한도 — 관제소가 오늘 3번 깨우려 했지만 되지 않았다. 보내면 이어 간다"


def test_case_11_daily_cap_mixed_says_woke_three_times():
    a = acct(A("edge04", 100, active=True, resets=T5), nxt="")
    st = {"woken": [{"sid": "s1", "uuid": "u0", "at": D(0, 0, 10)}, {"sid": "s1", "uuid": "u1", "at": D(0, 0, 20), "ok": False},
                    {"sid": "s1", "uuid": "u2", "at": D(0, 0, 40)}]}
    c = run(a, "any", state=st)
    assert c.tail == "계정 한도 · 오늘 3번 깨움"
    assert c.now_text == "edge04 이번 주 한도 — 관제소가 오늘 3번 깨웠지만 다시 섰다. 보내면 이어 간다"


def test_case_11_other_sessions_attempts_do_not_count():
    a = acct(A("edge04", 40, active=True), nxt="")
    st = {"woken": [{"sid": "other", "uuid": "u", "at": D(0, 0, 40), "ok": False}] * 3}
    assert run(a, "any", state=st).owner == "console"


@pytest.mark.parametrize("kw", [{"marked": True}, {"hit_at": NOW - 8 * 86400}])
def test_case_12_marked_or_old_never_woken(kw):
    a = acct(A("edge04", 40, active=True), nxt="")
    c = run(a, "any", **kw)
    assert (c.owner, c.reason, c.tail, c.head) == ("human", "marked", "계정 한도 · 자동으로 안 깨움", "")
    assert "관제소가 " in c.now_text and c.now_text.startswith("edge04 이번 주 한도 — ")


def test_case_13_interactive_session_shows_active_reset():
    c = run(switch_off(), "any", interactive=True)
    assert (c.owner, c.reason, c.wake_at, c.tail, c.head) == ("human", "interactive", T5, "계정 한도 · 05:00 풀림", "")


def test_case_13_interactive_wins_over_marked():
    """m2 — 사람 터미널 세션은 표지(배치 깨우기 끔 등)가 서도 `interactive` 다 — 카드가 세지 않는다(행렬 13번)."""
    c = run(switch_off(), "any", interactive=True, marked=True)
    assert (c.owner, c.reason) == ("human", "interactive")
    a = acct(A("edge03", 20, active=True), nxt="")
    assert run(a, "any", why="login", interactive=True, marked=True).reason == "interactive"


def test_case_14_snapshot_missing_does_not_throw():
    c = run(None, "any")
    assert (c.owner, c.reason, c.tail, c.head, c.wake_at, c.soon) == ("human", "unknown", "계정 한도 · 풀릴 때 모름", "", None, False)
    assert c.now_text.startswith("이번 주 한도 — ")


def test_case_14_snapshot_without_active_row():
    assert run(acct(A("edge01", 10)), "any").tail == "계정 한도 · 풀릴 때 모름"


def test_case_14_session_limit_without_session_usage():
    """옛 꼴 스냅숏(5시간 칸 없음)의 5시간 한도 — 다시 설 수 있어 깨우지 않는다."""
    a = acct(A("edge04", 40, active=True), nxt="")
    c = run(a, "any", window="session")
    assert (c.owner, c.tail) == ("human", "계정 한도 · 풀릴 때 모름")
    assert run(a, "any", window="weekly").owner == "console"


def test_case_14_session_window_with_session_known_is_judged():
    a = acct(A("edge04", 40, active=True, session=10), nxt="")
    assert run(a, "any", window="session").owner == "console"


# ---- 행렬 15 ---------------------------------------------------------------------

def test_case_15_reset_unknown_still_console():
    a = acct(A("edge04", 100, active=True), A("edge01", 20), switch_pct=0, nxt="")
    c = run(a, "any")
    assert (c.owner, c.wake_at, c.soon, c.reason) == ("console", None, False, "auto")
    assert c.tail == "풀리면 깨움" and c.head == "풀리면 관제소가 깨운다"
    assert c.now_text == f"edge04 이번 주 한도 — 풀리면 관제소가 깨운다. {SEND}"


def test_case_15_all_limited_without_any_reset():
    a = acct(A("edge04", 100, active=True), A("edge01", 100), nxt="")
    assert run(a, "any").tail == "풀리면 깨움"
    assert run(a, "after_switch").tail == "풀리면 깨움"


def test_reset_text_fills_the_active_reset_until_the_login_moves():
    """스냅숏에 풀림이 비면 한도 글의 재설정 글이 그 계정의 때다 — 한도 줄 뒤 로그인이 안 바뀐 때만."""
    a = acct(A("edge04", 100, active=True), A("edge01", 20), switch_pct=0, nxt="")
    text = f"{(HIT_H := datetime.datetime.fromtimestamp(T5)).hour % 12 or 12}{'am' if HIT_H.hour < 12 else 'pm'}"
    c = run(a, "any", resets_text=text)
    assert c.wake_at == T5 and c.tail == "05:00 깨움"
    moved = acct(A("edge04", 100, active=True), A("edge01", 20), switch_pct=0, nxt="", switched_at=D(0, 0, 50))
    assert run(moved, "any", resets_text=text).wake_at is None


# ---- 행렬 16~19 : 로그인 끊김 -----------------------------------------------------

LOGIN_NOW = "로그인이 끊겨 섰다 — 이 머신 로그인이 다른 계정으로 바뀌면 관제소가 깨운다"


@pytest.mark.parametrize("mode", ["any", "after_switch"])
def test_case_16_login_with_healthy_account(mode):
    a = acct(A("edge03", 20, active=True, error=True), A("edge04", 20), nxt="")
    c = run(a, mode, why="login", window="")
    assert (c.owner, c.why, c.soon, c.reason, c.wake_at) == ("console", "login", False, "auto", None)
    assert (c.tail, c.head) == ("계정 바뀌면 깨움", "계정이 바뀌면 관제소가 깨운다")
    assert c.now_text == LOGIN_NOW


def test_case_17_login_without_healthy_account():
    a = acct(A("edge03", 20, active=True, error=True), A("edge04", 100, resets=T9, error=True), nxt="")
    c = run(a, "any", why="login", window="")
    assert (c.owner, c.tail, c.head, c.now_text) == ("console", "계정 바뀌면 깨움", "계정이 바뀌면 관제소가 깨운다", LOGIN_NOW)


def test_case_16_login_after_the_login_moved_is_soon():
    a = acct(A("edge04", 20, active=True), nxt="", switched_at=D(0, 0, 50))
    c = run(a, "any", why="login")
    assert (c.owner, c.soon, c.tail, c.head) == ("console", True, "곧 깨움", SOON)
    assert c.now_text == "로그인이 끊겨 섰다 — 이 머신 로그인이 바뀌었다. 관제소가 10분 안에 깨운다"


@pytest.mark.parametrize("sw,err", [(0, False), (D(0, 0, 10), False), (D(0, 0, 50), True)])
def test_case_16_login_same_account_or_still_broken_waits(sw, err):
    a = acct(A("edge04", 20, active=True, error=err), nxt="", switched_at=sw)
    c = run(a, "any", why="login")
    assert (c.soon, c.tail) == (False, "계정 바뀌면 깨움")


def test_case_16_login_needs_the_login_switch_even_when_active_has_no_room():
    a = acct(A("edge04", 100, active=True, resets=T9), nxt="")       # 여유 없음 — 로그인 갈래는 여유를 안 본다
    assert run(a, "any", why="login").owner == "console"


def test_case_18_login_wake_off_is_human():
    a = acct(A("edge03", 20, active=True, error=True), A("edge04", 20), nxt="")
    c = run(a, "off", why="login")
    assert (c.owner, c.reason, c.tail, c.head) == ("human", "off", "로그인 끊김 · 자동으로 안 깨움", "")
    assert c.now_text == "로그인이 끊겨 섰다 — 자동 깨우기가 꺼져 있다. 계정을 바꾸고 대화에서 보낸다"


def test_case_19_login_daily_cap_is_human():
    a = acct(A("edge03", 20, active=True, error=True), A("edge04", 20), nxt="")
    c = run(a, "any", why="login", state=fails(3, ok=True))
    assert (c.owner, c.reason, c.tail) == ("human", "cap", "로그인 끊김 · 오늘 3번 깨움")
    assert c.now_text == "로그인이 끊겨 섰다 — 관제소가 오늘 3번 깨웠지만 다시 섰다. 계정을 확인하고 보내면 이어 간다"


def test_login_marked_and_snapshot_missing_are_human():
    assert run(None, "any", why="login").owner == "human"
    a = acct(A("edge03", 20, active=True), nxt="")
    assert run(a, "any", why="login", marked=True).tail == "로그인 끊김 · 자동으로 안 깨움"


def test_case_snapshot_missing_is_fine_for_every_mode():
    for mode in ("any", "after_switch", "off"):
        for why in ("limit", "login"):
            c = run(None, mode, why=why)
            assert c.owner == "human" and c.tail


# ---- 글 도우미 -------------------------------------------------------------------

def test_when_text_today():
    assert limitcase.when_text(D(0, 0), D(0, 0, 5)) == "00:00"
    assert limitcase.when_text(D(0, 15, 30), NOW) == "15:30"


def test_when_text_tomorrow():
    assert limitcase.when_text(D(1, 0), NOW) == "내일 00:00"


def test_when_text_later():
    t = TODAY + datetime.timedelta(days=2)
    assert limitcase.when_text(D(2, 15), NOW) == f"{t.strftime('%m-%d')} 15:00"


def test_resets_epoch_two_shapes():
    base = datetime.datetime(2026, 10, 3, 12, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=9))).timestamp()
    t = limitcase.resets_epoch("7:20pm (Asia/Seoul)", base)
    assert datetime.datetime.fromtimestamp(t, datetime.timezone(datetime.timedelta(hours=9))).isoformat() == "2026-10-03T19:20:00+09:00"
    t = limitcase.resets_epoch("12am (Asia/Seoul)", base)                  # 한도 줄 뒤 처음 오는 자정
    assert datetime.datetime.fromtimestamp(t, datetime.timezone(datetime.timedelta(hours=9))).isoformat() == "2026-10-04T00:00:00+09:00"
    t = limitcase.resets_epoch("Oct 5, 2pm (Asia/Seoul)", base)
    assert datetime.datetime.fromtimestamp(t, datetime.timezone(datetime.timedelta(hours=9))).isoformat() == "2026-10-05T14:00:00+09:00"
    assert limitcase.resets_epoch("곧", base) is None and limitcase.resets_epoch("7pm", None) is None


# ---- acctroom.rows ---------------------------------------------------------------

def test_rows_keeps_error():
    acctroom.publish([{"name": "a1", "weekly_pct": 10, "resets_at": None, "active": True, "error": True},
                      {"name": "a2", "weekly_pct": 20, "resets_at": None, "active": False}],
                     now=NOW, switch_pct=90, next_name="a2", switched_at=5)
    got = acctroom.rows(now=NOW)
    assert [(r["name"], r["error"]) for r in got["rows"]] == [("a1", True), ("a2", False)]
    assert (got["switch_pct"], got["next"], got["switched_at"]) == (90, "a2", 5)
    raw = json.load(open(config.ACCT_ROOM_PATH, encoding="utf-8"))["accounts"]
    assert raw[0]["error"] is True and "error" not in raw[1]              # 참일 때만 적는다


def test_rows_none_when_missing_or_stale(tmp_path):
    assert acctroom.rows(now=NOW) is None
    acctroom.publish([{"name": "a1", "weekly_pct": 10, "resets_at": None, "active": True}], now=NOW)
    assert acctroom.rows(now=NOW + acctroom.STALE_S + 1) is None
    old = acctroom.rows(now=NOW)
    assert old["rows"][0]["name"] == "a1" and (old["switch_pct"], old["next"], old["switched_at"]) == (0, "", 0)


def test_rows_keeps_no_auto():
    """자동 전환에서 뺀 표시(이슈 #20486) — 참일 때만 적고, 읽을 때는 늘 bool 이다."""
    acctroom.publish([{"name": "a1", "weekly_pct": 10, "resets_at": None, "active": True, "no_auto": True},
                      {"name": "a2", "weekly_pct": 20, "resets_at": None, "active": False, "no_auto": False}], now=NOW)
    assert [(r["name"], r["no_auto"]) for r in acctroom.rows(now=NOW)["rows"]] == [("a1", True), ("a2", False)]
    raw = json.load(open(config.ACCT_ROOM_PATH, encoding="utf-8"))["accounts"]
    assert raw[0]["no_auto"] is True and "no_auto" not in raw[1]


# ---- 자동 전환에서 뺀 계정(이슈 #20486) ----------------------------------------------

def test_excluded_account_is_not_the_one_that_frees_up():
    """뺀 계정이 먼저 풀려도 관제소가 그리로 바꾸지 않는다 — 깨울 때는 나머지 가운데 이른 풀림이다."""
    a = all_limited(active_t=D(1, 15), other_t=T9)
    a["rows"].append(dict(A("fin03", 100, resets=T5), no_auto=True))
    c = run(a, "any")
    assert c.wake_at == T9 and "edge01 이 먼저 풀린다" in c.head and "fin03" not in c.head + c.now_text
    assert "모든 계정 한도" in c.head                                        # 뺀 계정도 한도라 거짓이 아니다


def test_excluded_account_with_room_does_not_read_as_all_limited():
    """뺀 계정에 여유가 있으면 「모든 계정 한도」라고 하지 않고, 카드 제목도 같은 말을 쓴다."""
    import limitcard
    a = all_limited(active_t=T9, other_t=T5)
    a["rows"].append(dict(A("whbaek76", 5), no_auto=True))
    c = run(a, "any")
    assert (c.owner, c.wake_at) == ("console", T5)
    assert c.head == "05:00 에 관제소가 깨운다 · 자동 전환 계정 모두 한도 · edge01 이 먼저 풀린다"
    assert c.now_text == f"자동 전환 계정이 모두 한도 — 05:00 에 edge01 이 풀리면 관제소가 깨운다. {SEND}"
    assert limitcard._wait_title(c.head) == "자동 전환 계정 모두 한도 — 05:00 에 관제소가 깨운다(edge01 이 먼저 풀린다)"


# ---- of_row ----------------------------------------------------------------------

def _row(**kw):
    base = {"sid": "s1", "iid": 7, "limit_why": "limit", "limit_at": datetime.datetime.fromtimestamp(HIT, datetime.timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%S.000Z"), "limit_resets": "Oct 5, 2pm (Asia/Seoul)"}
    base.update(kw)
    return base


def test_of_row_none_without_limit(conn):
    assert limitcase.of_row(conn, _row(limit_why=""), now=NOW) is None
    assert limitcase.of_row(conn, {}, now=NOW) is None


def test_of_row_reads_snapshot_state_and_settings(conn):
    limitcase.clear_cache()
    acctroom.publish([{"name": "edge04", "weekly_pct": 100, "resets_at": iso(T5), "active": True},
                      {"name": "edge01", "weekly_pct": 20, "resets_at": None, "active": False}], now=NOW)
    c = limitcase.of_row(conn, _row(), now=NOW)
    assert (c.owner, c.wake_at, c.tail) == ("console", T5, "05:00 깨움")
    limitcase.clear_cache()
    tracker.setting_set(conn, "launch.limit_wake", "off")
    assert limitcase.of_row(conn, _row(), now=NOW).reason == "off"


def test_of_row_marked_and_batch_rows(conn):
    limitcase.clear_cache()
    acctroom.publish([{"name": "edge04", "weekly_pct": 100, "resets_at": iso(T5), "active": True}], now=NOW)
    assert limitcase.of_row(conn, _row(limit_marked=True), now=NOW).reason == "marked"
    assert limitcase.of_row(conn, _row(iid=None), now=NOW).owner == "console"          # 배치 깨우기 켜짐(공장값)
    tracker.setting_set(conn, "launch.limit_wake_batch", "0")
    assert limitcase.of_row(conn, _row(iid=None), now=NOW).reason == "marked"
    assert limitcase.of_row(conn, _row(limit_human=True), now=NOW).reason == "interactive"


def test_of_row_batch_off_interactive_row_is_interactive(conn):
    """m2 — `limit_wake_batch=0` 에서 이슈 없는 사람 터미널 세션은 표지 행이 아니라 `interactive` 다."""
    limitcase.clear_cache()
    acctroom.publish([{"name": "edge04", "weekly_pct": 100, "resets_at": iso(T5), "active": True}], now=NOW)
    tracker.setting_set(conn, "launch.limit_wake_batch", "0")
    assert limitcase.of_row(conn, _row(iid=None, limit_human=True), now=NOW).reason == "interactive"


def test_of_row_marks_what_collect_live_never_wakes(conn, monkeypatch):
    """I2 — 목록·대화·카드가 한 판정을 읽는다: 자동 발사 문(`launchgate.block(by="own")`)이 막는 이슈(사람 보류)와 잡 표지
    `limit_wake: False` 인 잡이 띄운 세션은 `of_row` 가 스스로 표지 행으로 친다(부르는 쪽이 `marked` 를 안 줘도)."""
    import batch
    limitcase.clear_cache()
    acctroom.publish([{"name": "edge04", "weekly_pct": 40, "resets_at": None, "active": True}], now=NOW)
    iid = tracker.create(conn, "한도 이슈", size="M")
    assert limitcase.of_row(conn, _row(iid=iid), now=NOW).owner == "console"          # 문이 안 막으면 관제소 몫
    conn.execute("UPDATE issue SET state='hold' WHERE id=?", (iid,))
    conn.commit()
    c = limitcase.of_row(conn, _row(iid=iid), now=NOW)
    assert (c.owner, c.reason) == ("human", "marked") and "10분 안에" not in c.now_text
    monkeypatch.setattr(batch, "CATALOG", {"nightly": {"limit_wake": False}})
    monkeypatch.setattr(tracker, "catalog_launch_ids", lambda c, k, limit=50: {"bgjob001"} if k == "nightly" else set())
    assert limitcase.of_row(conn, _row(iid=None, bg="bgjob001"), now=NOW).reason == "marked"
    assert limitcase.of_row(conn, _row(iid=None, bg="other001"), now=NOW).owner == "console"
    # bg 를 모르는 행(대화 면)은 세션 id 로 세션 행의 bg 를 찾는다
    iid2 = tracker.create(conn, "잡 이슈", size="M")
    tracker.add_session(conn, iid2, f"i{iid2}x1", claude_sid="sid-job", bg_id="bgjob001")
    assert limitcase.of_row(conn, _row(iid=iid2, sid="sid-job"), now=NOW).reason == "marked"


def test_of_row_window_from_resets_text(conn):
    limitcase.clear_cache()
    acctroom.publish([{"name": "edge04", "weekly_pct": 40, "resets_at": None, "active": True}], now=NOW)    # 5시간 칸 없음
    assert limitcase.of_row(conn, _row(limit_resets="7:20pm (Asia/Seoul)"), now=NOW).reason == "unknown"
    assert limitcase.of_row(conn, _row(limit_resets="Oct 5, 2pm (Asia/Seoul)"), now=NOW).owner == "console"


def test_of_row_counts_todays_wakes_from_the_state_file(conn):
    limitcase.clear_cache()
    acctroom.publish([{"name": "edge04", "weekly_pct": 40, "resets_at": None, "active": True}], now=NOW)
    limitwake.save_state(config.LIMIT_WAKE_PATH, fails(3))
    assert limitcase.of_row(conn, _row(), now=NOW).reason == "cap"


def test_of_row_cache_follows_the_files(conn):
    limitcase.clear_cache()
    acctroom.publish([{"name": "edge04", "weekly_pct": 40, "resets_at": None, "active": True}], now=NOW)
    assert limitcase.of_row(conn, _row(), now=NOW).soon is True
    acctroom.publish([{"name": "edge04", "weekly_pct": 100, "resets_at": iso(T5), "active": True},
                      {"name": "edge01", "weekly_pct": 100, "resets_at": iso(T9), "active": False}], now=NOW + 1)
    os.utime(config.ACCT_ROOM_PATH, ns=(1, 2))                              # 같은 크기여도 mtime 이 다르면 다시 읽는다
    assert limitcase.of_row(conn, _row(), now=NOW + 1).soon is False
