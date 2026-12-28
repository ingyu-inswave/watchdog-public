"""한도 알림 카드(이슈 #20290, 설계서 4.1·판단 29~31·빈칸 11) — 한 판에 카드 하나(표지 `wd.acct`).

차례·소리 규칙은 순수 함수 `limitcard.step` 으로, 판 상태 파일·`after_wake`·`on_switch`·`tick` 은 가짜 emit 으로 잰다.
「세션 막힘」 알림 거르기(`tick._stops`)와 표지(`notify._slot`)도 여기서 잰다."""
import json
import time

import pytest

import config
import limitcard
import limitcase
import notify

NOW = time.mktime((2026, 12, 11, 12, 0, 0, 0, 0, -1))
DAY = 86400
T_MID = time.mktime((2026, 12, 12, 0, 0, 0, 0, 0, -1))      # 내일 00:00
C = limitcase.Case


def item(sid, case, *, title="작업", iid=7):
    return {"sid": sid, "iid": iid, "title": title, "case": case}


SOON = C("console", "limit", None, True, "auto", "곧 깨움", limitcase.SOON, "…")
ALL = C("console", "limit", T_MID, False, "auto", "내일 00:00 깨움",
        "내일 00:00 에 관제소가 깨운다 · 모든 계정 한도 · edge01 이 먼저 풀린다", "…")
OFF = C("human", "limit", T_MID, False, "off", "계정 한도 · 내일 00:00 풀림", "", "…")
CAP = C("human", "limit", None, False, "cap", "계정 한도 · 오늘 3번 깨움", "", "…")
TERM = C("human", "limit", None, False, "interactive", "계정 한도 · 00:00 풀림", "", "…")
LOGIN = C("console", "login", None, False, "auto", "계정 바뀌면 깨움", "계정이 바뀌면 관제소가 깨운다", "…")


def acct(*, healthy=True):
    rows = [{"name": "edge01", "active": True, "weekly_pct": 99, "session_pct": 10, "resets_at": None,
             "session_resets_at": None, "error": True}]
    rows.append({"name": "edge02", "active": False, "weekly_pct": 10 if healthy else 99, "session_pct": 5,
                 "resets_at": None, "session_resets_at": None, "error": False})
    return {"rows": rows, "switch_pct": 95, "next": "edge02" if healthy else "", "switched_at": 0}


def step(state, cases, **kw):
    kw.setdefault("mode", "any")
    kw.setdefault("now", NOW)
    return limitcard.step(state, cases, kw.pop("acct", acct()), **kw)


# ---- 차례(순수) ------------------------------------------------------------------

def test_step_first_hit_switchable():
    st, msg = step({}, [item("s1", SOON)])
    assert st["open"] and st["since"] == int(NOW) and st["step"] == "1"
    assert msg["kind"] == "limit_wake" and msg["sound"] is False
    assert msg["title"] == "계정 한도 — 곧 다른 계정으로 이어 간다" and msg["url"] == "/issues#wf-g-resv"


def test_step_all_limited():
    st, msg = step({}, [item("s1", ALL)])
    assert st["step"] == "1′" and msg["kind"] == "acct_limit" and msg["sound"] is True
    assert msg["title"] == "모든 계정 한도 — 내일 00:00 에 관제소가 깨운다(edge01 이 먼저 풀린다)"
    assert msg["url"] == "/issues#wf-g-resv"


def test_step_all_limited_variant_auto_off():
    """행렬 5번 — 자동 끔 + any 는 「모든 계정 한도」가 거짓이라 「계정 한도 — 00:00 에 관제소가 깨운다(edge04 가 풀린다)」."""
    c = ALL._replace(head="내일 00:00 에 관제소가 깨운다 · edge04 가 풀린다")
    _st, msg = step({}, [item("s1", c)])
    assert msg["title"] == "계정 한도 — 내일 00:00 에 관제소가 깨운다(edge04 가 풀린다)" and msg["sound"] is True


def test_step_wake_off():
    st, msg = step({}, [item("s1", OFF, title="빌드 고침", iid=12)], mode="off")
    assert st["step"] == "1″" and msg["kind"] == "acct_limit" and msg["sound"] is True
    assert msg["title"] == "계정 한도 — 계정을 바꾸면 들고 있던 글부터 보낸다" and msg["url"] == "/infra/claude"
    assert msg["body"].startswith("#12 빌드 고침")                     # 본문 첫머리가 멈춘 것의 이름


def test_step_unknown_goes_to_my_turn():
    """행렬 14번 — 스냅숏 없음은 1″ 이지만 계정 화면이 없을 수 있어 누르면 내 차례."""
    unk = C("human", "limit", None, False, "unknown", "계정 한도 · 풀릴 때 모름", "", "…")
    _st, msg = step({}, [item("s1", unk)], acct=None)
    assert msg["sound"] is True and msg["url"] == "/issues#wf-g-me"


def test_step_after_wake_failed():
    """하루 상한(실패 포함 3번)이 남으면 차례 2 의 「내 손이 필요」 — 소리 한 번."""
    st, msg = limitcard.step_after_wake({"open": True, "since": int(NOW), "step": "1", "sounded": [], "eid": "e"},
                                        {"woken": 1, "live": 1, "resume": 0, "held": 0, "failed": 0, "later": 0,
                                         "cap": ["s2"], "failed_sids": [], "marked_live": 0, "acct": "edge02",
                                         "stuck": [{"sid": "s2", "issue_id": 9, "bg": "b2", "why": "cap"}]},
                                        names={9: "#9 배포"}, now=NOW)
    assert st["step"] == "2" and msg["kind"] == "acct_limit" and msg["sound"] is True
    assert msg["title"] == "내 손이 필요 — 1개 다시 돎 · 1개는 멈춘 채" and msg["url"] == "/issues#wf-g-me"
    assert msg["body"].startswith("#9 배포")


def test_step_after_wake_one_failure_is_quiet():
    """깨우기 한 번 실패(하루 3번 안)는 다음 tick 에 다시 하므로 소리 없이 「1개는 다시 깨운다」(강제 변경 7)."""
    _st, msg = limitcard.step_after_wake({}, {"woken": 2, "live": 2, "resume": 0, "held": 0, "failed": 1, "later": 0,
                                              "cap": [], "failed_sids": ["s3"], "marked_live": 0, "acct": "edge02",
                                              "stuck": [{"sid": "s3", "issue_id": None, "bg": "b3", "why": "failed"}]},
                                         names={}, now=NOW)
    assert msg["sound"] is False and msg["kind"] == "limit_wake"
    assert msg["title"] == "계정 한도 — 2개 다시 돎 · 1개는 다시 깨운다"


def test_step_after_wake_push_only():
    st, msg = limitcard.step_after_wake({}, {"woken": 1, "live": 1, "resume": 0, "held": 0, "failed": 0, "later": 0,
                                             "cap": [], "failed_sids": [], "marked_live": 2, "acct": "edge02",
                                             "stuck": []}, names={}, now=NOW)
    assert st["open"] and st["step"] == "2"                               # 판이 없었으면 연다(행렬 8번은 바로 2)
    assert msg["sound"] is False and msg["kind"] == "limit_wake"
    assert msg["title"] == "계정 한도 — 1개 다시 돎 · 2개는 멈춘 채"
    assert "배치 화면에서 본다" in msg["body"] and msg["url"] == "/issues#wf-g-resv"


def test_one_sound_per_step():
    st, msg = step({}, [item("s1", ALL)])
    assert msg["sound"] is True
    st2, msg2 = step(st, [item("s1", ALL)])
    assert msg2 is None                                                    # 같은 차례 같은 글 — 다시 안 낸다
    st3, msg3 = step(st2, [item("s1", ALL), item("s2", OFF)])
    assert st3["step"] == "1″" and msg3["sound"] is False                 # 첫 소리는 한 판에 한 번(1′·1″)
    cap = {"woken": 0, "live": 0, "resume": 0, "held": 0, "failed": 0, "later": 0, "cap": ["s1"], "failed_sids": [],
           "marked_live": 0, "acct": "edge01", "stuck": []}
    st4, msg4 = limitcard.step_after_wake(st3, cap, names={}, now=NOW)
    assert msg4["sound"] is True                                          # 실패·상한이면 한 번 더
    cap2 = dict(cap, cap=["s2"])
    _st5, msg5 = limitcard.step_after_wake(st4, cap2, names={}, now=NOW)
    assert msg5 is None or msg5["sound"] is False


def test_step_does_not_fall_back_to_one_after_wake():
    """깨운 직후 tick 이 아직 한도 줄을 읽어도(대화 기록이 늦다) 차례 2 카드를 「곧 이어 간다」로 되돌리지 않는다."""
    st = {"open": True, "since": int(NOW), "step": "2", "sounded": [], "eid": "e", "title": "x"}
    st2, msg = step(st, [item("s1", SOON)])
    assert msg is None and st2["step"] == "2"


def test_close_when_zero():
    st, _ = step({}, [item("s1", ALL)])
    st2, msg = step(st, [], now=NOW + 600)
    assert st2["open"] is False and msg["sound"] is False and msg["kind"] == "acct_limit"     # 울린 판 — 폰 카드를 조용히(I4)
    assert msg["eid"] == st["eid"]                                                            # 끝 카드 dedup 이 판마다 갈린다(I3)
    assert msg["title"].startswith("계정 한도 끝")
    st3, msg3 = step(st2, [], now=NOW + 1200)
    assert msg3 is None and st3["open"] is False
    st4, msg4 = step(st3, [item("s9", ALL)], now=NOW + 1800)              # 끝난 뒤 새 한도 글은 새 판 — 소리 갈래 다시
    assert st4["open"] and st4["since"] == int(NOW + 1800) and msg4["sound"] is True


def test_close_without_card_is_silent():
    """판에 낸 카드가 없으면(터미널 세션뿐) 닫을 때도 안 낸다."""
    st, msg = step({}, [item("t1", TERM)])
    assert msg is None and not st.get("open")


def test_close_after_7_days():
    st, _ = step({}, [item("s1", ALL)])
    st2, msg = step(st, [item("s1", ALL)], now=NOW + 7 * DAY + 1)
    assert st2["open"] is False and msg is None
    st3, msg3 = step(st2, [item("s1", ALL)], now=NOW + 7 * DAY + 601)
    assert st3["open"] is False and msg3 is None                          # 7일 넘게 선 세션이 새 판을 또 열지 않는다
    st4, msg4 = step(st3, [item("s1", ALL), item("s2", ALL)], now=NOW + 7 * DAY + 1200)
    assert st4["open"] and msg4["sound"] is True                          # 새 세션이 서면 새 판


def test_login_only_no_healthy_account():
    st, msg = step({}, [item("g1", LOGIN)], acct=acct(healthy=False))
    assert st["step"] == "login" and msg["sound"] is True and msg["kind"] == "acct_limit"
    assert msg["title"] == "로그인 끊김 — 재로그인이 필요하다" and msg["url"] == "/infra/claude"
    _st, msg2 = step({}, [item("g1", LOGIN)], acct=acct(healthy=True))
    assert msg2["title"] == "로그인 끊김 — 계정을 바꾸면 관제소가 깨운다" and msg2["url"] == "/infra/claude"
    off = LOGIN._replace(owner="human", reason="off", tail="로그인 끊김 · 자동으로 안 깨움", head="")
    _st, msg3 = step({}, [item("g1", off)], mode="off")
    assert msg3["title"] == "로그인 끊김 — 계정을 바꾸고 대화에서 보낸다"


def test_terminal_sessions_are_not_counted():
    st, msg = step({}, [item("t1", TERM), item("s1", SOON)])
    assert msg["title"] == "계정 한도 — 곧 다른 계정으로 이어 간다" and st["n"] == 1


# ---- 상태 파일·부수효과 -----------------------------------------------------------

class Emits:
    def __init__(self):
        self.got = []

    def __call__(self, kind, title, **kw):
        self.got.append(dict(kw, kind=kind, title=title))
        return True


def test_restart_keeps_state(conn):
    em = Emits()
    rows = [{"sid": "s1", "iid": None, "title": "잡", "live": True, "kind": "limit", "limit_why": "limit"}]
    limitcard.tick(conn, now=NOW, emit=em, rows=rows, case_of=lambda c, r, now: ALL)
    assert len(em.got) == 1 and em.got[0]["kind"] == "acct_limit" and em.got[0]["prio"] == 4
    assert em.got[0]["url"].endswith("/issues#wf-g-resv") and em.got[0]["dedup"].startswith("acct:")
    with open(config.LIMIT_CARD_PATH, encoding="utf-8") as f:
        saved = json.load(f)
    assert saved["open"] is True and saved["sounded"] == ["1′"]
    # 콘솔이 다시 떠도(모듈 상태 없음) 파일로 이어 쓴다 — 소리 갈래를 다시 울리지 않는다
    limitcard.tick(conn, now=NOW + 600, emit=em, rows=rows, case_of=lambda c, r, now: ALL)
    assert len(em.got) == 1


def test_broken_state_file_reads_closed(tmp_path):
    p = tmp_path / "card.json"
    p.write_text("{깨짐", encoding="utf-8")
    assert limitcard.load(str(p)) == {"open": False}


def test_tick_skips_closed_issue_rows(conn):
    em = Emits()
    rows = [{"sid": "s1", "iid": 3, "title": "닫힘", "live": False, "kind": "closed", "limit_why": "limit"},
            {"sid": "s2", "iid": 4, "title": "보통", "live": True, "kind": "working", "limit_why": ""}]
    limitcard.tick(conn, now=NOW, emit=em, rows=rows, case_of=lambda c, r, now: ALL)
    assert em.got == []


def test_on_switch_rewrites_open_card_only(conn):
    em = Emits()
    assert limitcard.on_switch("edge01", "edge02", ok=True, detail="edge01 주간 97%", now=NOW, emit=em) is False
    assert em.got == []                                                   # 판이 없으면 플러그인이 지금처럼 자기 알림
    limitcard.tick(conn, now=NOW, emit=em, rows=[{"sid": "s1", "iid": None, "title": "잡", "live": True,
                                                  "limit_why": "limit", "kind": "limit"}],
                   case_of=lambda c, r, now: SOON)
    assert limitcard.on_switch("edge01", "edge02", ok=True, detail="edge01 주간 97%", now=NOW + 60, emit=em) is True
    last = em.got[-1]
    assert last["kind"] == "limit_wake" and "edge02" in last["title"] and last["body"] == "edge01 주간 97%"
    assert limitcard.on_switch("edge02", "", ok=False, detail="edge03 로 못 바꿨다: 오류", now=NOW + 120, emit=em) is True
    fail = em.got[-1]
    assert fail["kind"] == "acct_limit" and fail["prio"] == 4 and fail["url"].endswith("/infra/claude")
    assert "edge03 로 못 바꿨다" in fail["body"]


def test_after_wake_emits_step_two(conn):
    em = Emits()
    limitcard.after_wake({"woken": 2, "live": 1, "resume": 1, "held": 0, "failed": 0, "later": 0, "cap": [],
                          "failed_sids": [], "marked_live": 0, "acct": "edge02", "stuck": []}, now=NOW, emit=em)
    assert len(em.got) == 1 and em.got[0]["title"] == "계정 한도 — 2개 다시 돎" and em.got[0]["kind"] == "limit_wake"


# ---- 표지·「세션 막힘」 거르기 ----------------------------------------------------

def test_slot_acct_kinds_wd_acct():
    for k in ("acct_switch", "acct_switch_fail", "limit_wake", "acct_limit"):
        for cls in ("todo", "check", "info", "loud"):
            assert notify._slot(cls, 5, None, kind=k) == "wd.acct"
    assert notify._slot("todo", 5, None, kind="decision") == "n5"
    assert notify._slot("info", 5, None) == "i5"
    assert notify._slot("info", None, None, kind="acct_limit") is None


def test_acct_limit_is_a_demand():
    import notifications
    assert "acct_limit" in notify.KINDS and notify.is_notice("acct_limit") is False
    assert notifications.KIND_LABEL["acct_limit"] == "계정 한도"
    assert notifications.KNOWN_PRIO["acct_limit"] == 4


def test_tick_no_blocked_alert_for_limit(monkeypatch, tmp_path, conn):
    """한도·로그인 갈래(`block == "limit"`)로 선 세션은 「세션 막힘」을 내지 않는다(판단 29) — 물음으로 선 세션은 그대로 낸다."""
    import hashlib
    import types

    import sessionlist
    import tick

    def ctx(block, kind):
        return types.SimpleNamespace(sig=types.SimpleNamespace(block=block, live=True, want="보낼까요?", ref=None, detail=""),
                                     v=types.SimpleNamespace(group="wait", kind=kind), rnd=types.SimpleNamespace(iid=7, sid="s")), []
    table = {"aaaaaaaa": ctx("limit", "limit"), "bbbbbbbb": ctx("ask", "ask")}
    monkeypatch.setattr(sessionlist, "context_for", lambda c, bg: table.get(bg))
    assert {b: s.state for b, s in tick._stops(["aaaaaaaa", "bbbbbbbb"]).items()} == {"aaaaaaaa": "machine", "bbbbbbbb": "blocked"}
    sent = []
    tick.check_agents(lambda: [{"id": b, "state": "blocked"} for b in table], str(tmp_path / "s.json"),
                      lambda ids: [{"bg_id": b, "issue_id": 7, "title": "작업"} for b in ids],
                      emit_fn=lambda **kw: sent.append(kw) or True, stop_fn=tick._stops)
    assert [s["dedup"] for s in sent] == ["blocked:bbbbbbbb:" + hashlib.sha1("보낼까요?".encode()).hexdigest()[:8]]


def test_batch_wires_card(monkeypatch):
    """배치 10분 tick 이 `limitwake.run(card=limitcard.after_wake)` 로 깨우고, 판 진행 `limitcard.tick` 을 계정 여유 재개 뒤에 돈다."""
    import os

    import batch
    import limitwake
    got = {}
    monkeypatch.setattr(limitwake, "run", lambda c, **kw: got.update(kw) or (0, ""))
    batch.limit_wake(NOW)
    assert got["card"] is limitcard.after_wake
    src = open(os.path.join(os.path.dirname(__file__), "..", "batch.py"), encoding="utf-8").read()
    main = src[src.index("_now_arg = sys.argv[1]"):]
    assert main.index("resume_on_acct(_now_arg") < main.index("limit_card(_now_arg)")
    seen = {}
    monkeypatch.setattr(limitcard, "tick", lambda c, *, now: seen.update(now=now))
    batch.limit_card(NOW)
    assert seen == {"now": NOW}


def test_card_path_is_next_to_wake_state():
    import os
    import wdhome
    assert os.path.basename(wdhome.path("limit-card.json")) == "limit-card.json"
    assert config.LIMIT_CARD_PATH != config.LIMIT_WAKE_PATH


@pytest.mark.parametrize("kind", ["acct_limit", "limit_wake"])
def test_kinds_known(kind):
    assert kind in notify.KINDS


# ---- 리뷰 반영(I3·I4·m1) -----------------------------------------------------------

def _row1():
    return [{"sid": "s1", "iid": None, "title": "잡", "live": True, "limit_why": "limit", "kind": "limit"}]


def test_end_cards_of_two_pans_have_distinct_dedups(conn):
    """I3 — 닫는 카드의 dedup 에 그 판의 eid 가 실린다 — 둘째 판의 끝 카드가 첫 판 끝 카드의 dedup(30일 창)에 막히지 않는다."""
    em = Emits()
    for t in (NOW, NOW + 3600):
        limitcard.tick(conn, now=t, emit=em, rows=_row1(), case_of=lambda c, r, now: ALL)
        limitcard.tick(conn, now=t + 600, emit=em, rows=[], case_of=lambda c, r, now: ALL)
    ends = [g for g in em.got if g["title"].startswith("계정 한도 끝")]
    assert len(ends) == 2 and ends[0]["dedup"] != ends[1]["dedup"]
    assert ends[0]["dedup"].startswith(f"acct:{int(NOW)}:") and ends[1]["dedup"].startswith(f"acct:{int(NOW + 3600)}:")


def test_quiet_rewrites_after_a_sound_replace_the_phone_card_silently(conn):
    """I4(가) — 폰에서 울린 판의 뒤 고쳐 쓰기(차례 2 조용히·전환 성공·끝 카드)는 낮 묶음 통지(`limit_wake`)가 아니라 요구 종류
    `acct_limit` 로 소리 표지 없이 낸다 — 폰 카드를 조용히 갈아 끼운다. 소리 표지(`ACCT_SOUND_TAG`)는 소리 차례에만."""
    em = Emits()
    limitcard.tick(conn, now=NOW, emit=em, rows=_row1(), case_of=lambda c, r, now: ALL)
    assert em.got[-1]["kind"] == "acct_limit" and notify.ACCT_SOUND_TAG in em.got[-1]["tags"]
    limitcard.after_wake({"woken": 1, "live": 1, "resume": 0, "held": 0, "failed": 0, "later": 0, "cap": [],
                          "failed_sids": [], "marked_live": 0, "acct": "edge02", "stuck": []}, now=NOW + 60, emit=em)
    assert limitcard.on_switch("edge01", "edge02", ok=True, detail="d", now=NOW + 90, emit=em, mode="any") is True
    limitcard.tick(conn, now=NOW + 600, emit=em, rows=[], case_of=lambda c, r, now: ALL)
    quiet = em.got[1:]
    assert len(quiet) == 3
    for g in quiet:
        assert (g["kind"], g["prio"], notify.ACCT_SOUND_TAG in (g.get("tags") or [])) == ("acct_limit", 3, False), g["title"]


def test_quiet_rewrites_of_a_never_sounded_pan_stay_notices(conn):
    """I4(가) — 한 번도 안 울린 판(차례 1 뿐)은 조용한 고쳐 쓰기가 지금처럼 통지 `limit_wake`(낮 묶음)다."""
    em = Emits()
    limitcard.tick(conn, now=NOW, emit=em, rows=_row1(), case_of=lambda c, r, now: SOON)
    limitcard.after_wake({"woken": 1, "live": 1, "resume": 0, "held": 0, "failed": 0, "later": 0, "cap": [],
                          "failed_sids": [], "marked_live": 0, "acct": "edge02", "stuck": []}, now=NOW + 60, emit=em)
    limitcard.tick(conn, now=NOW + 600, emit=em, rows=[], case_of=lambda c, r, now: SOON)
    assert [g["kind"] for g in em.got] == ["limit_wake"] * 3
    assert not any(notify.ACCT_SOUND_TAG in (g.get("tags") or []) for g in em.got)


def test_switch_failure_always_sounds_even_after_help_sounded(conn):
    """I4(나) — 자동 전환 실패는 늘 요구다: 차례 2 소리를 이미 냈어도, 같은 글로 두 번 실패해도 소리 `acct_limit` 를 내고 True."""
    em = Emits()
    limitcard.tick(conn, now=NOW, emit=em, rows=_row1(), case_of=lambda c, r, now: ALL)
    limitcard.after_wake({"woken": 0, "live": 0, "resume": 0, "held": 0, "failed": 0, "later": 0, "cap": ["s1"],
                          "failed_sids": [], "marked_live": 0, "acct": "edge01", "stuck": []}, now=NOW + 60, emit=em)
    assert em.got[-1]["prio"] == 4                                        # 상한 — 차례 2 소리를 이미 냈다
    for t in (NOW + 120, NOW + 180):
        assert limitcard.on_switch("edge01", "", ok=False, detail="못 바꿨다", now=t, emit=em) is True
        g = em.got[-1]
        assert (g["kind"], g["prio"], notify.ACCT_SOUND_TAG in g["tags"]) == ("acct_limit", 4, True)
        assert g["title"] == "자동 전환 실패 — 내 손이 필요" and g["url"].endswith("/infra/claude")
    assert em.got[-1]["dedup"] != em.got[-2]["dedup"]


def test_switch_success_text_says_what_is_true_when_wake_is_off(conn):
    """m1 — 깨우기가 꺼져 있으면(`launch.limit_wake=off`) 「곧 이어 간다」고 약속하지 않는다."""
    em = Emits()
    limitcard.tick(conn, now=NOW, emit=em, rows=_row1(), case_of=lambda c, r, now: SOON)
    assert limitcard.on_switch("edge01", "edge02", ok=True, detail="", now=NOW + 60, emit=em, mode="off") is True
    t = em.got[-1]["title"]
    assert "edge02" in t and "곧 이어 간다" not in t and "보내면 이어 간다" in t
    limitcard.tick(conn, now=NOW + 120, emit=em, rows=_row1(), case_of=lambda c, r, now: SOON)
    import tracker
    tracker.setting_set(conn, "launch.limit_wake", "any")
    assert limitcard.on_switch("edge01", "edge03", ok=True, detail="", now=NOW + 180, emit=em) is True   # 설정에서 읽는다
    assert em.got[-1]["title"].endswith("곧 이어 간다")
