# tests/test_sessionchat_limit.py
"""대화 지금 줄의 계정 한도 갈래와 깨운 뒤 관제소 사건 줄(이슈 #20290 Task 6, 시안 판단 26·28, 매트릭스
`specs/2026-12-12-20290-limit-realign.md`)."""
import pathlib
import re

import limitcase
import limitwake
import sessionchat
import sessionchat_data as sd
import transcript_data as td

HERE = pathlib.Path(__file__).resolve().parents[1]
WEEKLY = "You've hit your weekly limit · resets 12am (Asia/Seoul)"
LOGIN = "Please run /login · API Error: 401"


def C(owner, now_text, *, why="limit", reason="auto", soon=False):
    return limitcase.Case(owner, why, None, soon, reason, "", "", now_text)


# 시안 `index.html` 나2 표의 지금 줄 글 그대로(갈래 넷) + 로그인 끊김
SOON = C("console", "edge03 이번 주 한도 — 관제소가 edge04 로 바꿔 10분 안에 깨운다", soon=True)
WAITS = C("console", "모든 계정이 한도 — 00:00 에 edge01 이 풀리면 관제소가 깨운다. 지금 보내는 글은 계정 여유가 생기면 보낸다")
OFF = C("human", "edge04 이번 주 한도, 00:00 풀림 — 자동 깨우기가 꺼져 있다. 계정을 바꾸면 들고 있던 글부터 보낸다", reason="off")
CAP = C("human", "edge04 이번 주 한도 — 관제소가 오늘 3번 깨웠지만 다시 섰다. 보내면 이어 간다", reason="cap")
LOGIN_C = C("console", "로그인이 끊겨 섰다 — 이 머신 로그인이 다른 계정으로 바뀌면 관제소가 깨운다", why="login")


def _limit_nl(case, kind="limit"):
    return {"kind": kind, "tool": None, "turn_t0": None, "at": None, "pending": False, "limit": {"why": case.why},
            "sub": "", "case": case}


def _txt(html):
    return re.sub(r"<[^>]+>", "", html)


# ── 지금 줄 ────────────────────────────────────────────────────────────────

def test_now_line_four_branches_say_the_case_text():
    for case in (SOON, WAITS, OFF, CAP, LOGIN_C):
        h = sessionchat._now_html(_limit_nl(case))
        assert 'data-kind="limit"' in h
        assert case.now_text in _txt(h)


def test_now_line_console_branch_is_quiet_token_and_human_branch_is_warning():
    quiet = sessionchat._now_html(_limit_nl(WAITS))
    assert '<span class="k idle">' in quiet and ">token<" in quiet and ">warning<" not in quiet
    hand = sessionchat._now_html(_limit_nl(CAP))
    assert '<span class="k warn">' in hand and ">warning<" in hand


def test_now_line_account_link_only_where_a_person_must_switch():
    """판단 31·나2 — 관제소가 깨우지 않는 갈래(1″: 꺼짐·자동 전환 뒤에만)와 로그인 끊김은 계정 화면으로 간다."""
    off = sessionchat._now_html(_limit_nl(OFF))
    assert 'href="/infra/claude"' in off and "계정 화면" in _txt(off)
    no_switch = C("human", "edge04 이번 주 한도, 00:00 풀림 — 자동 전환 뒤에만 깨우게 되어 있다. …", reason="no_switch")
    assert 'href="/infra/claude"' in sessionchat._now_html(_limit_nl(no_switch))
    assert 'href="/infra/claude"' in sessionchat._now_html(_limit_nl(LOGIN_C))
    for case in (SOON, WAITS, CAP):
        assert "/infra/claude" not in sessionchat._now_html(_limit_nl(case))


def test_now_line_without_a_case_makes_no_promise():
    for why, word in (("limit", "계정 한도로 섰다"), ("login", "로그인이 끊겨 섰다")):
        nl = dict(_limit_nl(SOON), case=None, limit={"why": why})
        t = _txt(sessionchat._now_html(nl))
        assert word in t and "깨운다" not in t and "이어 띄운다" not in t


def test_ended_limit_session_now_line_is_visible_and_says_the_case():
    """끝난 세션의 지금 줄은 `gone`(CSS 가 숨긴다) — 한도로 끝났으면 한도 줄로 보인다."""
    h = sessionchat._now_html(_limit_nl(WAITS, kind="gone"))
    assert 'data-kind="limit"' in h and 'data-kind="gone"' not in h and WAITS.now_text in _txt(h)
    plain = dict(_limit_nl(WAITS, kind="gone"), case=None, limit=None)
    assert 'data-kind="gone"' in sessionchat._now_html(plain)


def test_false_promise_is_gone_from_the_code():
    for f in ("sessionchat.py", "talkview.py", "web/sessionchat.js", "web/busy.js"):
        assert "한도가 풀리면 이어 띄운다" not in (HERE / f).read_text(encoding="utf-8"), f


def _view(conn, iid, registry, monkeypatch, case):
    got = []

    def of_row(_conn, srow, **kw):
        got.append((dict(srow), kw))
        return case
    monkeypatch.setattr(limitcase, "of_row", of_row)
    v = sessionchat.session_view(conn, iid, sd.SID, agents=sd.live(status="idle"), registry=registry, now=sd.NOW)
    return v, got


def test_session_view_live_limit_reads_the_case_for_this_session(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1"), td.answer("하는 중"),
                                         dict(td.answer(WEEKLY, ts=td.T(9)), isApiErrorMessage=True, uuid="lim-1")])
    v, got = _view(conn, iid, [sd.reg(status="idle")], monkeypatch, WAITS)
    assert v["nl"]["kind"] == "limit" and v["nl"]["case"] is WAITS
    srow, kw = got[0]
    assert (srow["limit_why"], srow["limit_at"], srow["limit_resets"], srow["sid"], srow["iid"]) == (
        "limit", td.T(9), "12am (Asia/Seoul)", sd.SID, iid)
    assert kw.get("interactive") is False
    mid = sessionchat.render_mid(conn, v["nl"], prow=None, now=sd.NOW, keys=sessionchat._Keys())
    assert WAITS.now_text in _txt(mid)


def test_session_view_held_issue_now_line_is_the_human_text_like_the_list(conn, tmp_path, monkeypatch):
    """I2 — 사람 보류 이슈의 한도 세션은 관제소가 깨우지 않는다(`limitwake.collect_live` 가 거른다). 대화 지금 줄도 목록 행과
    같은 판정(사람 몫 「자동으로 안 깨움」)을 읽어 「10분 안에 깨운다」를 약속하지 않는다."""
    import acctroom
    import tracker
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1"), td.answer("하는 중"),
                                         dict(td.answer(WEEKLY, ts=td.T(9)), isApiErrorMessage=True, uuid="lim-1")])
    limitcase.clear_cache()
    acctroom.publish([{"name": "edge04", "weekly_pct": 40, "resets_at": None, "active": True}], now=sd.NOW)

    def view():
        return sessionchat.session_view(conn, iid, sd.SID, agents=sd.live(status="idle"), registry=[sd.reg(status="idle")],
                                        now=sd.NOW)["nl"]["case"]
    assert view().owner == "console"                                   # 문이 안 막으면 관제소 몫(대조)
    conn.execute("UPDATE issue SET state='hold' WHERE id=?", (iid,))
    conn.commit()
    case = view()
    assert (case.owner, case.reason) == ("human", "marked") and "10분 안에" not in case.now_text
    listed = {"limit_why": "limit", "limit_at": td.T(9), "limit_resets": "12am (Asia/Seoul)", "limit_window": "weekly", "sid": sd.SID, "iid": iid,
              "bg": sd.BG}                                              # 세션 목록 행 꼴 — 목록도 같은 판정이다
    assert limitcase.of_row(conn, listed, now=sd.NOW) == case
    assert not hasattr(__import__("sessionlist"), "_limit_marked")     # 표지 셈은 `limitcase` 한 곳


def test_session_view_ended_login_session_carries_the_case(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1"),
                                         dict(td.answer(LOGIN, ts=td.T(9)), isApiErrorMessage=True, uuid="lim-2")])
    v, got = _view(conn, iid, [], monkeypatch, LOGIN_C)
    assert v["nl"]["kind"] == "gone" and v["nl"]["case"] is LOGIN_C and got[0][0]["limit_why"] == "login"
    mid = sessionchat.render_mid(conn, v["nl"], prow=None, now=sd.NOW, keys=sessionchat._Keys())
    assert 'data-kind="limit"' in mid and LOGIN_C.now_text in _txt(mid)


def test_session_view_plain_ended_session_reads_no_case(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1"), td.answer("끝")])
    v, got = _view(conn, iid, [], monkeypatch, WAITS)
    assert v["nl"]["kind"] == "gone" and v["nl"].get("case") is None and got == []


# ── 깨운 뒤 관제소 사건 줄 ─────────────────────────────────────────────────

def _ctx():
    return sessionchat.LogCtx(iid=7, chats=[], lads={}, files={}, alive=True, keys=sessionchat._Keys())


def _lines(rows):
    return sessionchat.session_lines(rows, _ctx())


WAKE = limitwake.WAKE_TEXT.format(acct="edge01(주간 12%)")


def test_wake_heads_match_limitwake_texts():
    assert limitwake.WAKE_TEXT.startswith(sessionchat.WAKE_HEADS[0])
    if hasattr(limitwake, "LOGIN_WAKE_TEXT"):
        assert limitwake.LOGIN_WAKE_TEXT.startswith(sessionchat.WAKE_HEADS[1])
    assert all(h.startswith("[관제소] ") for h in sessionchat.WAKE_HEADS)


def test_wake_prompt_is_a_centered_console_event_line_not_my_text():
    with sd.pinned_tz("Asia/Seoul"):
        for row in (td.turn_user(WAKE, "p2", kind="", ts=td.T(5)),                  # 이어 띄운 세션의 첫 글
                    td.turn_user(WAKE, "p2", ti=2, ts=td.T(5)),                     # 사람 글 꼴(첫 턴 아님)
                    td.peer_turn(WAKE, "p2", ts=td.T(5))):                          # 산 세션 소켓
            lines = _lines([td.turn_user("일", "p1"), td.answer("하는 중"), row, td.answer("이어 간다", ts=td.T(7))])
            evt = [ln for ln in lines if 'class="ln evt"' in ln.html]
            assert len(evt) == 1, row
            assert _txt(evt[0].html).replace("token", "") == "11:20 관제소가 깨움 — edge01 로 이어 감"
            assert ">token<" in evt[0].html
            assert not any(WAKE[:20] in ln.html for ln in lines if ln is not evt[0])
            assert not any("발사 프롬프트" in ln.html or "ln other" in ln.html for ln in lines[2:])


def test_login_wake_and_account_without_usage():
    text = limitwake.WAKE_TEXT.format(acct="edge03")
    login = getattr(limitwake, "LOGIN_WAKE_TEXT", None)
    cases = [(text, "edge03 으로")] + ([(login.format(acct="edge02(주간 40%)"), "edge02 로")] if login else [])
    with sd.pinned_tz("Asia/Seoul"):
        for t, tail in cases:
            lines = _lines([td.turn_user(t, "p2", kind="", ts=td.T(5))])
            evt = [ln for ln in lines if 'class="ln evt"' in ln.html]
            assert len(evt) == 1 and _txt(evt[0].html).endswith(f"관제소가 깨움 — {tail} 이어 감")


def test_same_words_without_the_console_head_stay_my_text():
    """사람이 깨운 글을 복사해 손으로 보냄 — 머리 `[관제소]` 가 없으면 사건 줄이 아니다(검토 초점)."""
    bare = WAKE.removeprefix("[관제소] ")
    lines = _lines([td.turn_user("일", "p1"), td.answer("하는 중"), td.turn_user(bare, "p2", ti=2, ts=td.T(5))])
    assert not any('class="ln evt"' in ln.html for ln in lines)
    assert any("ln other human" in ln.html and bare in ln.html for ln in lines)


def test_live_limit_or_login_session_now_line_is_limit_even_when_blocked():
    """CLI 가 「막힘」으로 적어도 한도·로그인 끊김 글로 선 산 세션은 물음(`ask`)이 아니라 한도 갈래다(`block` 과 같은 차례)."""
    import transcript
    for text, why in ((WEEKLY, "limit"), (LOGIN, "login")):
        rows = [td.turn_user("일", "p1"), dict(td.answer(text, ts=td.T(9)), isApiErrorMessage=True, uuid="x")]
        for state in ("blocked", ""):
            nl = transcript.now_line(rows, reg={"status": "idle"}, ask_state=state)
            assert nl["kind"] == "limit" and nl["limit"]["why"] == why, (why, state)
    rows = [td.turn_user("일", "p1"), td.answer("어느 쪽으로 할까?", ts=td.T(9))]
    assert transcript.now_line(rows, reg={"status": "idle"}, ask_state="blocked")["kind"] == "ask"


def test_limit_sig_is_the_phone_subtitle_of_the_case():
    """폰 부제 신호(`sig["lim"]`) — 세션 목록 상태 줄과 같은 글을 첫 낱말과 깨울 때로 나눈다(이슈 #20290 시안 나3)."""
    import json
    import html
    wake = limitcase.Case("console", "limit", None, False, "auto", "00:00 깨움", "", "")
    assert sessionchat.limit_sig(wake) == {"w": "계정 한도", "rest": "00:00 깨움", "me": False}
    hand = limitcase.Case("human", "limit", None, False, "off", "계정 한도 · 00:00 풀림", "", "")
    assert sessionchat.limit_sig(hand) == {"w": "계정 한도", "rest": "00:00 풀림", "me": True}
    login = limitcase.Case("console", "login", None, False, "auto", "계정 바뀌면 깨움", "", "")
    assert sessionchat.limit_sig(login)["w"] == "로그인 끊김" and sessionchat.limit_sig(None) is None
    a = sessionchat.sig_attrs({"kind": "gone", "case": wake}, [], [], 1.0)
    sig = json.loads(html.unescape(a.split('data-sig="', 1)[1].rsplit('"', 1)[0]))
    assert sig["kind"] == "gone" and sig["lim"]["rest"] == "00:00 깨움"
