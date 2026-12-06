"""관제소 채팅(이슈 #596) — 채팅 표·chat 모듈·프롬프트 절·라우트.

google 플러그인으로 옮겼다(판 G, #1022). 표를 읽고 쓰는 `chat_*` 일곱은 tracker 에서 chat 으로 왔다."""
import datetime

import pytest

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import chat  # noqa: E402
import tracker  # noqa: E402

_TODAY = datetime.date.today()


@pytest.fixture(autouse=True)
def _fixed_token(monkeypatch):
    """POST 시험이 기계의 진짜 토큰 파일에 기대지 않게 고정 토큰을 깐다(이슈 #1025).

    안 막으면 `~/.watchdog/token` 이 없는 기계에서 토큰이 빈 글이 되고 콘솔이 fail-closed 403 을 낸다.
    """
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def _at(days_ago, hh="10:00:00"):
    d = _TODAY - datetime.timedelta(days=days_ago)
    return f"{d.isoformat()}T{hh}+09:00"


def _row(n, days_ago=1, space="spaces/A"):
    return {"space": space, "space_label": "시험 공간", "msg": f"{space}/messages/{n}",
            "at": _at(days_ago), "sender": "홍길동 <h@example.com>", "text": f"메시지 {n}"}


def test_chat_add_dedups_by_msg():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "채팅 시험", size="M")
        assert chat.chat_add(conn, iid, [_row(1), _row(2)], "pick") == 2
        assert chat.chat_add(conn, iid, [_row(2), _row(3)], "pick") == 1
        conn.commit()
        rows = chat.chat_rows(conn, iid)
        assert [r["msg"] for r in rows] == [f"spaces/A/messages/{n}" for n in (3, 2, 1)] or len(rows) == 3
        assert chat.chat_count(conn, iid) == 3
        assert chat.chat_rows(conn, iid, limit=2).__len__() == 2
    finally:
        conn.close()


def test_chat_sub_unique_and_advance():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "구독 시험", size="M")
        sid = chat.chat_sub_add(conn, iid, "spaces/A", "시험 공간", _at(3))
        assert sid is not None
        assert chat.chat_sub_add(conn, iid, "spaces/A", "시험 공간", _at(2)) is None
        chat.chat_sub_advance(conn, sid, _at(0))
        conn.commit()
        subs = chat.chat_subs(conn, iid)
        assert len(subs) == 1 and subs[0]["cursor"] == _at(0)
        assert chat.chat_sub_remove(conn, sid) is True
        assert chat.chat_sub_remove(conn, sid) is False
        assert chat.chat_subs(conn, iid) == []
    finally:
        conn.close()


import json


def _jsonl(rows):
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def _msg(n, days_ago=1, text=None):
    return {"name": f"spaces/A/messages/{n}", "at": _at(days_ago), "sender_id": "users/1",
            "sender": "홍길동 <h@example.com>", "text": text or f"메시지 {n}", "attachments": 0}


def test_fetch_spaces_parses_jsonl(monkeypatch):
    monkeypatch.setattr(chat, "_run", lambda argv: _jsonl([
        {"name": "spaces/A", "type": "SPACE", "label": "시험 공간", "last_active": _at(1)}]))
    assert chat.fetch_spaces() == [
        {"name": "spaces/A", "type": "SPACE", "label": "시험 공간", "last_active": _at(1)}]


def test_fetch_messages_passes_since_and_limit(monkeypatch):
    seen = {}
    def fake(argv):
        seen["argv"] = argv
        return _jsonl([_msg(1)])
    monkeypatch.setattr(chat, "_run", fake)
    rows = chat.fetch_messages("spaces/A", since=_at(3), limit=7)
    assert rows == [_msg(1)]
    assert seen["argv"][:3] == [chat.GCHAT_PY, "gchat.py", "messages"]
    assert "--json" in seen["argv"] and "--since" in seen["argv"] and "--limit" in seen["argv"]
    assert seen["argv"][seen["argv"].index("--since") + 1] == _at(3)
    assert seen["argv"][seen["argv"].index("--limit") + 1] == "7"


def test_collect_for_launch_adds_and_advances_cursor(monkeypatch):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "수집 시험", size="M")
        sid = chat.chat_sub_add(conn, iid, "spaces/A", "시험 공간", _at(3))
        conn.commit()
        monkeypatch.setattr(chat, "_run", lambda argv: _jsonl([_msg(1, 2), _msg(2, 1)]))
        n, failed = chat.collect_for_launch(conn, iid)
        conn.commit()
        assert (n, failed) == (2, [])
        assert chat.chat_count(conn, iid) == 2
        assert chat.chat_subs(conn, iid)[0]["cursor"] == _at(1)
        # 변이 그물: 커서가 안 나가면 같은 픽스처가 다시 들어온다 — 유니크가 막아 0건이어야 한다
        n2, _ = chat.collect_for_launch(conn, iid)
        assert n2 == 0 and chat.chat_count(conn, iid) == 2
    finally:
        conn.close()


def test_collect_for_launch_isolates_failure(monkeypatch):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "실패 시험", size="M")
        chat.chat_sub_add(conn, iid, "spaces/A", "시험 공간", _at(3))
        conn.commit()
        def boom(argv):
            raise RuntimeError("토큰 만료")
        monkeypatch.setattr(chat, "_run", boom)
        assert chat.collect_for_launch(conn, iid) == (0, ["시험 공간"])
        assert chat.chat_subs(conn, iid)[0]["cursor"] == _at(3)
    finally:
        conn.close()


def test_prompt_block_caps_and_folds(monkeypatch):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "절 시험", size="M")
        rows = [dict(_row(n, days_ago=0), text=f"줄1\n줄2 {n}") for n in range(31)]
        chat.chat_add(conn, iid, rows, "pick")
        conn.commit()
    finally:
        conn.close()
    monkeypatch.setattr(chat, "_run", lambda argv: "")   # 구독 없음 — 불리면 안 되지만 방어
    block = chat.prompt_block(iid)
    assert block.startswith("\n채팅 전달분(최근이 위, 최대 30건")
    assert block.count("\n- ") == 30
    assert "(외 1건" in block
    assert "줄1 줄2" in block and "\n줄2" not in block


def test_prompt_block_empty_when_nothing():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "빈 절", size="M")
        conn.commit()
    finally:
        conn.close()
    assert chat.prompt_block(iid) == ""


def test_prompt_block_lists_subscription_command(monkeypatch):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "구독 절", size="M")
        chat.chat_sub_add(conn, iid, "spaces/A", "시험 공간", _at(2))
        conn.commit()
    finally:
        conn.close()
    monkeypatch.setattr(chat, "_run", lambda argv: _jsonl([_msg(1, 1)]))
    block = chat.prompt_block(iid)
    assert "구독 공간: 시험 공간" in block
    assert f'gchat.py messages "spaces/A" --since {_at(1)}' in block


def test_run_wraps_subprocess_errors_as_runtimeerror(monkeypatch):
    import subprocess

    def fake_timeout(*a, **k):
        raise subprocess.TimeoutExpired(cmd=["gchat.py"], timeout=1)
    monkeypatch.setattr(chat.subprocess, "run", fake_timeout)
    try:
        chat._run([chat.GCHAT_PY, "gchat.py", "spaces", "--json"])
        assert False, "RuntimeError 가 나야 한다"
    except RuntimeError:
        pass

    def fake_missing(*a, **k):
        raise FileNotFoundError("gchat.py 없음")
    monkeypatch.setattr(chat.subprocess, "run", fake_missing)
    try:
        chat._run([chat.GCHAT_PY, "gchat.py", "spaces", "--json"])
        assert False, "RuntimeError 가 나야 한다"
    except RuntimeError:
        pass


import issues


def test_session_prompt_includes_chat_block(monkeypatch):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "프롬프트 시험", size="M")
        chat.chat_add(conn, iid, [_row(1, 0)], "pick")
        conn.commit()
        row = tracker.get(conn, iid)
    finally:
        conn.close()
    p = issues.session_prompt(row)
    assert "채팅 전달분(최근이 위" in p
    assert "홍길동 <h@example.com>: 메시지 1" in p


def test_session_prompt_survives_chat_failure(monkeypatch):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "격리 시험", size="M")
        conn.commit()
        row = tracker.get(conn, iid)
    finally:
        conn.close()
    def boom(iid):
        raise RuntimeError("chat 모듈 폭발")
    monkeypatch.setattr(chat, "prompt_block", boom)
    p = issues.session_prompt(row)
    assert isinstance(p, str) and "격리 시험" in p and "채팅 전달분" not in p


def test_detail_shows_chat_card(monkeypatch):
    from helpers import LiveConsole
    monkeypatch.setattr(chat, "_run", lambda argv: "")
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "카드 시험", size="M")
        chat.chat_add(conn, iid, [_row(1, 0)], "pick")
        chat.chat_sub_add(conn, iid, "spaces/A", "시험 공간", _at(1))
        conn.commit()
    finally:
        conn.close()
    with LiveConsole() as c:
        status, body = c.get(f"/issues/{iid}")
    assert status == 200
    assert "채팅" in body and "메시지 1" in body and "시험 공간" in body
    assert "/chat/unsubscribe" in body
    # 행이 원문 앞뒤 맥락으로 가는 점프 링크다(이슈 #605) — 라우트를 지나서도 실린다
    assert "msg=spaces/A/messages/1" in body and f"issue={iid}" in body


def test_chat_page_and_pick_roundtrip(monkeypatch):
    from helpers import LiveConsole
    import console
    def fake(argv):
        if "spaces" in argv:
            return _jsonl([{"name": "spaces/A", "type": "SPACE", "label": "시험 공간", "last_active": _at(0)}])
        return _jsonl([_msg(1, 0), _msg(2, 0)])
    monkeypatch.setattr(chat, "_run", fake)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "전달 시험", size="M"); conn.commit()
    finally:
        conn.close()
    token = console._read_token()
    with LiveConsole() as c:
        status, body = c.get("/assist/chat?space=spaces/A")
        assert status == 200 and "메시지 1" in body and 'name="msg"' in body
        status, body = c.get("/fragment/chat-spaces")
        assert status == 200 and "시험 공간" in body
        fields = {"issue": str(iid), "space": "spaces/A", "space_label": "시험 공간",
                  "msg": ["spaces/A/messages/1", "spaces/A/messages/2"],
                  "msg_all": ["spaces/A/messages/1", "spaces/A/messages/2"],
                  "at": [_at(0), _at(0)], "sender": ["홍길동", "홍길동"],
                  "text": ["메시지 1", "메시지 2"]}
        status, loc, _ = c.post("/chat/pick", fields, token=token)
        assert status == 302 and loc.startswith("/assist/chat?space=spaces/A") and "picked=2" in loc
        status, loc, _ = c.post("/chat/pick", fields, token=token)
        assert status == 302 and "picked=0" in loc and "dup=2" in loc
        status, _, _ = c.post("/chat/pick", fields, token="")
        assert status == 403
    conn = tracker.connect()
    try:
        assert chat.chat_count(conn, iid) == 2
    finally:
        conn.close()


def test_chat_pick_unknown_issue_shows_alert(monkeypatch):
    from helpers import LiveConsole
    import console
    monkeypatch.setattr(chat, "_run", lambda argv: "")
    with LiveConsole() as c:
        status, _, body = c.post("/chat/pick", {"issue": "999999", "space": "spaces/A",
                                                "space_label": "x", "msg": ["spaces/A/messages/1"],
                                                "msg_all": ["spaces/A/messages/1"],
                                                "at": [_at(0)], "sender": ["a"], "text": ["b"]},
                                 token=console._read_token())
    assert status == 200 and "없는 이슈" in body


def test_chat_subscribe_and_unsubscribe(monkeypatch):
    from helpers import LiveConsole
    import console
    monkeypatch.setattr(chat, "_run", lambda argv: "")
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "구독 라우트", size="M"); conn.commit()
    finally:
        conn.close()
    token = console._read_token()
    with LiveConsole() as c:
        f = {"issue": str(iid), "space": "spaces/A", "space_label": "시험 공간", "since": _at(1)}
        status, loc, _ = c.post("/chat/subscribe", f, token=token)
        assert status == 302 and "subscribed=1" in loc
        status, _, body = c.post("/chat/subscribe", f, token=token)
        assert status == 200 and "이미 구독" in body
        conn = tracker.connect()
        try:
            sid = chat.chat_subs(conn, iid)[0]["id"]
        finally:
            conn.close()
        status, loc, _ = c.post("/chat/unsubscribe", {"issue": str(iid), "sub": str(sid)}, token=token)
        assert status == 302 and loc == f"/issues/{iid}"
    conn = tracker.connect()
    try:
        assert chat.chat_subs(conn, iid) == []
    finally:
        conn.close()


def test_pick_preserves_blank_text_field_alignment(monkeypatch):
    """F1(최종 리뷰) — 본문이 빈 메시지가 있으면 console.py 의 `parse_qs(raw)`
    가 그 `text=` 필드를 통째로 죽여 뒤 메시지들의 짝이 밀린다. B(본문 없음)를
    포함해 A·B·C 를 전부 골라도 각 행의 text 가 자기 msg 것이어야 한다."""
    import html as _html
    import re

    from helpers import LiveConsole
    import console

    def fake(argv):
        if "spaces" in argv:
            return _jsonl([{"name": "spaces/A", "type": "SPACE", "label": "시험 공간", "last_active": _at(0)}])
        # _msg 의 `text or f"메시지 {n}"` 기본값은 빈 문자열을 되살리므로,
        # 만든 뒤 필드를 덮어써 진짜 빈 본문을 만든다.
        b = _msg(2, 0)
        b["text"] = ""
        return _jsonl([_msg(1, 0, text="A 본문"), b, _msg(3, 0, text="C 본문")])
    monkeypatch.setattr(chat, "_run", fake)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "빈 본문 시험", size="M")
        conn.commit()
    finally:
        conn.close()
    token = console._read_token()
    with LiveConsole() as c:
        status, body = c.get("/assist/chat?space=spaces/A")
        assert status == 200
        # 화면이 실제로 내는 hidden 필드를 그대로 파싱해 폼을 짠다(픽스처 조립이 아니라
        # 렌더 결과를 그대로 재사용해야 parse_qs 의 빈 값 드롭을 실제로 재현한다).
        msg_names = re.findall(r'name="msg" value="([^"]*)"', body)
        def _vals(name):
            return [_html.unescape(v) for v in re.findall(rf'name="{name}" value="([^"]*)"', body)]
        fields = {"issue": str(iid), "space": "spaces/A", "space_label": "시험 공간",
                  "msg": msg_names, "msg_all": _vals("msg_all"), "at": _vals("at"),
                  "sender": _vals("sender"), "text": _vals("text")}
        assert len(msg_names) == 3
        status, loc, _ = c.post("/chat/pick", fields, token=token)
        assert status == 302 and "picked=3" in loc, f"status={status} loc={loc!r}"
    conn = tracker.connect()
    try:
        rows = {r["msg"]: r for r in chat.chat_rows(conn, iid)}
    finally:
        conn.close()
    assert rows[msg_names[0]]["text"] == "A 본문"
    assert rows[msg_names[2]]["text"] == "C 본문"
    assert rows[msg_names[1]]["text"] not in ("", "C 본문")


def test_delete_clears_chat_rows_and_frees_msg_for_reuse():
    """F2(최종 리뷰) — 이슈 삭제가 issue_chat·issue_chat_sub 를 안 지우면
    `msg UNIQUE` 때문에 그 메시지가 어떤 이슈에도 다시 전달되지 않는다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "삭제 시험", size="M")
        chat.chat_add(conn, iid, [_row(1)], "pick")
        chat.chat_sub_add(conn, iid, "spaces/A", "시험 공간", _at(3))
        conn.commit()
        assert chat.chat_count(conn, iid) == 1
        assert len(chat.chat_subs(conn, iid)) == 1

        assert tracker.delete(conn, iid) is True
        conn.commit()
        assert chat.chat_count(conn, iid) == 0
        assert chat.chat_subs(conn, iid) == []

        new_iid = tracker.create(conn, "재전달 시험", size="M")
        conn.commit()
        assert chat.chat_add(conn, new_iid, [_row(1)], "pick") == 1
    finally:
        conn.close()


def test_subscribe_rejects_closed_issue(monkeypatch):
    """F4(최종 리뷰) — 설계서 「오류 처리」: 닫힌 이슈엔 아무것도 쓰지 않는다."""
    from helpers import LiveConsole
    import console
    monkeypatch.setattr(chat, "_run", lambda argv: "")
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "닫힌 이슈 구독 시험", size="M")
        conn.commit()
        assert tracker.update(conn, iid, state="done") is True
        conn.commit()
    finally:
        conn.close()
    token = console._read_token()
    with LiveConsole() as c:
        f = {"issue": str(iid), "space": "spaces/A", "space_label": "시험 공간", "since": _at(1)}
        status, _, body = c.post("/chat/subscribe", f, token=token)
    assert status == 200 and "없는 이슈" in body
    conn = tracker.connect()
    try:
        assert chat.chat_subs(conn, iid) == []
    finally:
        conn.close()


def test_subscribe_accepts_doing_and_hold_issues(monkeypatch):
    """수리 라운드 2(F4 회귀) — `_issue_or_none` 이 `state != "open"` 로
    걸러 `doing`·`hold` 까지 "없는 이슈" 로 잘못 밀어냈다. 설계서(line 165)
    가 거르는 건 "닫힌 이슈"(`state == "done"`) 뿐이다."""
    from helpers import LiveConsole
    import console
    monkeypatch.setattr(chat, "_run", lambda argv: "")
    for state in ("doing", "hold"):
        conn = tracker.connect()
        try:
            iid = tracker.create(conn, f"{state} 이슈 구독 시험", size="M")
            conn.commit()
            assert tracker.update(conn, iid, state=state) is True
            conn.commit()
        finally:
            conn.close()
        token = console._read_token()
        with LiveConsole() as c:
            f = {"issue": str(iid), "space": "spaces/A", "space_label": "시험 공간", "since": _at(1)}
            status, loc, _ = c.post("/chat/subscribe", f, token=token)
        assert status == 302 and "subscribed=1" in loc, f"state={state} status={status} loc={loc!r}"
        conn = tracker.connect()
        try:
            assert len(chat.chat_subs(conn, iid)) == 1
        finally:
            conn.close()


def test_chat_left_the_menu_and_lives_under_assist():
    """채팅 방 화면은 비서 아래(`/assist/chat`)로 옮겼다 — 메뉴 칸·단축키 `z`·되돌아가기 표에서 빠진다(#2348 판 2)."""
    import ui
    assert all(p != "/chat" for items in ui.SUBNAV.values() for p, _l, _i in items)
    assert "/chat" not in issues.BACKS and "/chat" not in ui.HOTKEY_DEFAULTS
    assert ghelpers.page_fn("GET", "/assist/chat") is not None


# --- 채팅방 보기(이슈 #605) — 계약: specs/2026-09-15-chat-room-view.md ---------
import html as _html
import re
import urllib.parse

import chat_ui
import ui  # noqa: E402


def _m(n, days_ago, hh, sender_id="users/1", sender="홍길동 <h@example.com>", **extra):
    """시각·발신자를 고르는 메시지 픽스처 — `_msg` 는 시각이 10:00 고정이다."""
    m = {"name": f"spaces/A/messages/{n}", "at": _at(days_ago, hh), "sender_id": sender_id,
         "sender": sender, "text": f"메시지 {n}", "attachments": 0}
    m.update(extra)
    return m


def _argv_value(argv, flag):
    return argv[argv.index(flag) + 1] if flag in argv else None


def _markup(body):
    """화면 전용 CSS·JS 를 걷어 낸 본문. 그 두 상수는 B 가 채우는 값이라 `data-msg`·
    `chat-older-bar` 같은 글자가 스크립트 안에 섞여 마크업 검사를 흐린다."""
    return (body.replace(chat_ui.CHAT_CSS, "").replace(f"<script>{chat_ui.CHAT_JS}</script>", "")
            .replace(f"<script>{ui.FILTERBOX_JS}</script>", ""))


def _classes_by_msg(body):
    return {name: cls.split() for cls, name in
            re.findall(r'<div class="(chat-msg[^"]*)" data-msg="([^"]*)"', body)}


def test_fetch_messages_passes_before(monkeypatch):
    seen = {}
    def fake(argv):
        seen["argv"] = argv
        return _jsonl([_msg(1)])
    monkeypatch.setattr(chat, "_run", fake)
    chat.fetch_messages("spaces/A", before=_at(1), limit=chat.PAGE_LIMIT)
    assert _argv_value(seen["argv"], "--before") == _at(1)
    assert _argv_value(seen["argv"], "--limit") == "50"
    assert "--since" not in seen["argv"]


def test_activity_label_buckets_in_kst():
    # 올해·작년 칸을 조건문 없이 다 재려고 now 를 실행 연도 한가운데에 둔다 — 연도를
    # 실행 시점에서 세므로 달력이 픽스처에 도달하는 날이 없다.
    now = datetime.datetime(_TODAY.year, 6, 15, 12, 0, tzinfo=chat.KST)

    def z(dt):
        return dt.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    assert chat.activity_label(z(now.replace(hour=10, minute=46)), now) == "오늘 10:46"
    # KST 날짜로 가른다 — UTC 로는 전날(16:30Z)인 새벽 01:30 도 오늘이다
    assert chat.activity_label(z(now.replace(hour=1, minute=30)), now) == "오늘 01:30"
    assert chat.activity_label(z(now - datetime.timedelta(days=1)), now) == "어제"
    d = now - datetime.timedelta(days=30)
    assert chat.activity_label(d.isoformat(), now) == f"{d.month}/{d.day}"
    p = now.replace(year=now.year - 1)
    assert chat.activity_label(z(p), now) == f"{p.year}/{p.month}/{p.day}"
    assert chat.activity_label("", now) == ""
    assert chat.activity_label("알 수 없음", now) == ""


def test_day_label_weekday_and_past_year():
    now = datetime.datetime(_TODAY.year, 6, 15, 12, 0, tzinfo=chat.KST)
    monday = now.date() - datetime.timedelta(days=now.weekday())
    assert chat.day_label(monday, now) == f"{monday.month}월 {monday.day}일 월요일"
    assert chat.day_label(monday + datetime.timedelta(days=6), now).endswith(" 일요일")
    last = monday.replace(year=monday.year - 1)
    assert chat.day_label(last, now).startswith(f"{last.year}년 {last.month}월 {last.day}일 ")


def test_spaces_fragment_sorted_by_last_active_with_filter(monkeypatch):
    now = datetime.datetime.combine(_TODAY, datetime.time(12, 0), tzinfo=chat.KST)
    monkeypatch.setattr(chat, "_run", lambda argv: _jsonl([
        {"name": "spaces/OLD", "type": "SPACE", "label": "옛 공간", "last_active": _at(3)},
        {"name": "spaces/NONE", "type": "GROUP_CHAT", "label": "빈 활동", "last_active": ""},
        {"name": "spaces/NEW", "type": "DIRECT_MESSAGE", "label": "DM: Kim", "last_active": _at(0)},
        {"name": "spaces/MID", "type": "SPACE", "label": "어제 공간", "last_active": _at(1)}]))
    body = chat.render_spaces_fragment(selected="spaces/MID", now=now)
    assert re.findall(r'href="/assist/chat\?space=([^&"]*)', body) == [
        "spaces/NEW", "spaces/MID", "spaces/OLD", "spaces/NONE"]
    # 공용 거르기 칸(이슈 #20007 판 3) — 빈 채로 그리고(글은 화면 스크립트가 주소 q 에서), 기본 엔진의 목록 뿌리를 단다
    assert ui.filter_box("공간 이름", "공간", keys=("f",), lst="[data-wd-spaces]") in body
    assert 'placeholder="공간 이름 거르기"' in body and 'value=""' in body
    assert '<div class="rows chat-spaces" data-wd-spaces>' in body
    assert ui.filter_zero("공간이") in body and "chat-spaces-none" not in body
    assert re.findall(r'class="row chat-space sel" href="/assist/chat\?space=([^&"]*)', body) == ["spaces/MID"]
    # 행 = 기본 엔진의 거르는 줄(data-title — 대소문자는 모듈이 무시한다) · 칠할 이름(data-wd-name) · 방을 옮겨도 q 가 남는 링크
    assert 'data-title="DM: Kim" data-keepq ' in body
    assert body.count("data-keepq") == 4 and body.count('<span class="chat-space-name" data-wd-name>') == 4
    assert '<span class="chat-space-type">DM</span>' in body
    assert '<span class="chat-space-type">그룹</span>' in body
    assert f'<time class="chat-space-at" datetime="{_at(0)}">오늘 10:00</time>' in body
    assert f'datetime="{_at(1)}">어제</time>' in body
    assert 'datetime=""></time>' in body


def _room_fixture():
    me = "나 <me@example.com>"
    return [
        _m(1, 1, "10:00:00"),
        _m(2, 1, "10:04:00"),                        # 240초 — 앞과 한 묶음
        _m(3, 1, "10:20:00"),                        # 16분 — 새 묶음(이미 전달됨)
        _m(4, 0, "10:00:00"),                        # 날이 바뀜 — 새 묶음
        _m(5, 0, "10:01:00", sender_id="users/2", sender=me, mine=True, thread_reply=True),
        _m(6, 0, "10:02:00", sender_id="users/2", sender=me, mine=True),
    ]


def test_room_renders_oldest_first_with_days_groups_mine_and_done(monkeypatch):
    seen = []
    def fake(argv):
        seen.append(argv)
        return _jsonl(_room_fixture())
    monkeypatch.setattr(chat, "_run", fake)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "전달됨 표시", size="M")
        chat.chat_add(conn, iid, [dict(_row(3), at=_at(1, "10:20:00"))], "pick")
        conn.commit()
    finally:
        conn.close()
    raw = chat.render_page("tok", {"space": ["spaces/A"], "label": ["시험 공간"]})
    body = _markup(raw)
    # 최신 모드 — 기간 없이 최신 PAGE_LIMIT 건
    assert len(seen) == 1 and _argv_value(seen[0], "--limit") == str(chat.PAGE_LIMIT)
    assert "--since" not in seen[0] and "--before" not in seen[0]
    names = [f"spaces/A/messages/{n}" for n in range(1, 7)]
    assert re.findall(r'data-msg="([^"]*)"', body) == names       # 오래된 것이 위
    y, t = (_TODAY - datetime.timedelta(days=1)).isoformat(), _TODAY.isoformat()
    assert re.findall(r'<div class="chat-day" data-day="([^"]*)">', body) == [y, t]
    assert body.index(f'data-day="{y}">') < body.index(f'data-msg="{names[0]}"')
    assert (body.index(f'data-msg="{names[2]}"') < body.index(f'data-day="{t}">')
            < body.index(f'data-msg="{names[3]}"'))
    cls = _classes_by_msg(body)
    assert "chat-cont" not in cls[names[0]] and "chat-cont" in cls[names[1]]
    assert "chat-cont" not in cls[names[2]] and "chat-done" in cls[names[2]]
    assert "chat-cont" not in cls[names[3]]
    assert "chat-mine" in cls[names[4]] and "chat-cont" not in cls[names[4]]
    assert {"chat-mine", "chat-cont"} <= set(cls[names[5]])
    assert "chat-mine" not in cls[names[0]] and "chat-done" not in cls[names[0]]
    assert body.count('class="chat-done-badge"') == 1
    assert f'<a class="chat-done-badge" href="/issues/{iid}">#{iid} 전달됨</a>' in body
    assert f'name="msg" value="{names[2]}" class="chat-pick" disabled>' in body
    # 뒤로가기 폼 복원은 순번으로 체크를 되살린다 — 이전 조각을 끼운 뒤엔 다른 메시지에 얹힌다(리뷰 Important)
    assert body.count('type="checkbox" autocomplete="off" name="msg"') == body.count('name="msg" value=')
    assert f'name="msg" value="{names[0]}" class="chat-pick">' in body
    for k in ("msg_all", "at", "sender", "text"):                   # 짝 계약(#596 F1)
        assert len(re.findall(rf'name="{k}" value=', body)) == 6, k
    assert '<b class="chat-sender">홍길동</b>' in body and '<b class="chat-sender">나</b>' in body
    assert body.count('<span class="chat-tag">스레드 답글</span>') == 1
    assert f'<time datetime="{_at(0, "10:01:00")}">10:01</time>' in body
    assert '<div class="card chat-room" data-chat-room>' in body
    assert 'data-chat-count>6건</span>' in body
    assert '<div class="chat-log" data-space="spaces/A" data-label="시험 공간">' in body
    assert '<div class="chat-older-bar">' not in body                # 6건 < PAGE_LIMIT
    assert "data-chat-target" not in body and 'class="chat-ctx' not in body
    assert 'action="/chat/pick"' in body and 'formaction="/chat/subscribe"' in body
    assert 'class="btn chat-send"' in body and 'chat-send" disabled' not in body
    assert 'name="since" value="' in body and '<datalist id="chat-issues">' in body
    # 화면 전용 CSS 는 본문 앞, 스크립트는 본문 끝(셸 번들에 안 넣는다)
    js = f"<script>{chat_ui.CHAT_JS}</script>"
    assert raw.index(chat_ui.CHAT_CSS) < raw.index('<div class="chat-cols">') < raw.index(js)


def test_room_offers_older_only_when_page_full_and_ignores_old_since(monkeypatch):
    msgs = [_m(n, 1, f"09:{n:02d}:00") for n in range(chat.PAGE_LIMIT)]
    seen = []
    def fake(argv):
        seen.append(argv)
        return _jsonl(msgs)
    monkeypatch.setattr(chat, "_run", fake)
    body = _markup(chat.render_page("tok", {"space": ["spaces/A"], "since": [_at(3)[:10]]}))
    assert "--since" not in seen[0]                 # 옛 링크의 since 는 무시하고 최신으로 연다
    first = msgs[0]["at"]
    assert f'<div class="chat-older-bar"><button type="button" class="btn chat-older" data-before="{first}">' in body
    assert "이전 50건 더 보기" in body


def test_jump_mode_loads_context_around_target(monkeypatch):
    at = _at(1, "10:30:00")                         # issue_chat.at — KST 초 단위
    target = "spaces/A/messages/30"
    seen = []
    def fake(argv):
        seen.append(argv)
        if "--before" in argv:
            return _jsonl([_m(20, 1, "10:20:00"), _m(30, 1, "10:30:00")])
        return _jsonl([_m(30, 1, "10:30:00"), _m(40, 1, "10:40:00")])   # 겹침은 이름으로 한 번만
    monkeypatch.setattr(chat, "_run", fake)
    body = _markup(chat.render_page("tok", {"space": ["spaces/A"], "label": ["시험 공간"],
                                            "issue": ["7"], "msg": [target], "at": [at]}))
    pivot = (datetime.datetime.fromisoformat(at) + datetime.timedelta(seconds=1)).isoformat()
    older = [a for a in seen if "--before" in a]
    newer = [a for a in seen if "--since" in a]
    assert len(seen) == 2 and len(older) == 1 and len(newer) == 1
    assert _argv_value(older[0], "--before") == pivot
    assert _argv_value(older[0], "--limit") == str(chat.CONTEXT_EACH)
    assert _argv_value(newer[0], "--since") == pivot
    assert _argv_value(newer[0], "--limit") == str(chat.CONTEXT_EACH)
    assert re.findall(r'data-msg="([^"]*)"', body) == [
        "spaces/A/messages/20", target, "spaces/A/messages/40"]
    assert f'<div class="chat-log" data-space="spaces/A" data-label="시험 공간" data-chat-target="{target}">' in body
    assert '<div class="chat-ctx row-detail">' in body and "원문을 이 범위에서 찾지 못했다" not in body
    latest = "/assist/chat?space=spaces/A&label=" + urllib.parse.quote("시험 공간") + "&issue=7"
    bar = re.search(r'<div class="chat-newer-bar"><a href="([^"]*)"', body)
    assert bar and _html.unescape(bar.group(1)) == latest
    ctx = re.search(r'<div class="chat-ctx row-detail">.*?<a href="([^"]*)"', body)
    assert ctx and _html.unescape(ctx.group(1)) == latest
    assert '<div class="chat-older-bar">' not in body              # older 2건 < CONTEXT_EACH


def test_jump_mode_offers_older_when_context_full(monkeypatch):
    older = [_m(n, 1, f"09:{n:02d}:00") for n in range(chat.CONTEXT_EACH)]
    monkeypatch.setattr(chat, "_run", lambda argv: _jsonl(older if "--before" in argv else []))
    body = _markup(chat.render_page("tok", {"space": ["spaces/A"], "msg": [older[-1]["name"]],
                                            "at": [older[-1]["at"]]}))
    first = older[0]["at"]
    assert f'class="btn chat-older" data-before="{first}">' in body


def test_jump_mode_missing_target_is_a_notice_not_a_failure(monkeypatch):
    monkeypatch.setattr(chat, "_run", lambda argv: _jsonl(
        [_m(20, 1, "10:20:00")] if "--before" in argv else []))
    body = _markup(chat.render_page("tok", {"space": ["spaces/A"], "msg": ["spaces/A/messages/99"],
                                            "at": [_at(1, "10:30:00")]}))
    assert "원문을 이 범위에서 찾지 못했다 — 삭제됐거나 볼 수 없는 메시지일 수 있다" in body
    assert 'data-msg="spaces/A/messages/20"' in body and "data-chat-room" in body
    assert 'class="alert"' not in body


def test_room_fetch_failure_is_an_alert(monkeypatch):
    def boom(argv):
        raise RuntimeError("토큰 만료")
    monkeypatch.setattr(chat, "_run", boom)
    body = _markup(chat.render_page("tok", {"space": ["spaces/A"]}))
    assert "메시지를 못 가져왔다" in body and "토큰 만료" in body


def test_page_without_space_still_carries_chat_ui_assets(monkeypatch):
    monkeypatch.setattr(chat, "_run", lambda argv: "")
    raw = chat.render_page("tok", {})
    assert chat_ui.CHAT_CSS in raw and f"<script>{chat_ui.CHAT_JS}</script>" in raw
    assert '<div class="chat-cols">' in raw and "/fragment/chat-spaces" in raw
    # 공용 거르기 모듈이 화면 스크립트 앞(adopt 가 조각의 칸에 wdFilter.mount 를 부른다)
    assert raw.index(f"<script>{ui.FILTERBOX_JS}</script>") < raw.index(f"<script>{chat_ui.CHAT_JS}</script>")


def test_older_fragment_returns_chunk_through_route(monkeypatch):
    from helpers import LiveConsole
    seen = []
    def fake(argv):
        seen.append(argv)
        return _jsonl([_m(1, 2, "23:59:00"), _m(2, 1, "00:01:00")])
    monkeypatch.setattr(chat, "_run", fake)
    before = _at(1, "09:00:00")
    with LiveConsole() as c:
        status, body = c.get("/fragment/chat-older?space=spaces/A&label="
                             + urllib.parse.quote("시험 공간") + "&before=" + urllib.parse.quote(before))
    assert status == 200
    first = _at(2, "23:59:00")
    assert body.startswith(f'<div class="chat-chunk" data-count="2" data-more="0" data-before="{first}">')
    assert body.endswith("</div>")
    assert _argv_value(seen[0], "--before") == before
    assert _argv_value(seen[0], "--limit") == str(chat.PAGE_LIMIT) and "--since" not in seen[0]
    # 본 화면과 같은 조각 함수 — 날짜 구분선·체크박스·hidden 짝이 같이 온다
    assert body.count('<div class="chat-day"') == 2 and body.count('class="chat-pick"') == 2
    assert len(re.findall(r'name="msg_all" value=', body)) == 2


def test_older_fragment_more_flag_and_failures_keep_chunk_shape(monkeypatch):
    older = ghelpers.page_fn("GET", "/fragment/chat-older")   # 옛 console.fragment_response 갈래
    msgs = [_m(n, 1, f"08:{n:02d}:00") for n in range(chat.PAGE_LIMIT)]
    monkeypatch.setattr(chat, "_run", lambda argv: _jsonl(msgs))
    q = {"space": ["spaces/A"], "label": ["x"], "before": [_at(0)]}
    code, body, _ = older("/fragment/chat-older", q)
    assert code == 200 and f'data-count="{chat.PAGE_LIMIT}" data-more="1"' in body

    def boom(argv):
        raise RuntimeError("토큰 만료")
    monkeypatch.setattr(chat, "_run", boom)
    code, body, _ = older("/fragment/chat-older", q)
    assert (code, body) == (
        200, '<div class="chat-chunk" data-count="0" data-more="1" data-error="토큰 만료"></div>')

    # 기준 시각을 못 읽으면 gchat 을 부르지 않고 같은 모양으로 실패를 알린다
    called = []
    monkeypatch.setattr(chat, "_run", lambda argv: called.append(argv) or "")
    code, body, _ = older("/fragment/chat-older", {"space": ["spaces/A"], "before": ["--limit"]})
    assert code == 200 and body.startswith('<div class="chat-chunk" data-count="0" data-more="1" data-error="')
    assert called == []


def test_pick_stores_lf_when_browser_posts_crlf(monkeypatch):
    from helpers import LiveConsole
    import console
    monkeypatch.setattr(chat, "_run", lambda argv: "")
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "CRLF 시험", size="M"); conn.commit()
    finally:
        conn.close()
    names = ["spaces/A/messages/1", "spaces/A/messages/2"]
    fields = {"issue": str(iid), "space": "spaces/A", "space_label": "시험 공간", "since": _at(0),
              "msg": names, "msg_all": names, "at": [_at(0), _at(0)], "sender": ["a", "b"],
              "text": ["줄1\r\n줄2\r\n", "옛 맥\r줄"]}
    with LiveConsole() as c:
        status, loc, _ = c.post("/chat/pick", fields, token=console._read_token())
    assert status == 302 and "picked=2" in loc
    assert "since=" not in loc and "&label=" in loc and f"&issue={iid}" in loc
    conn = tracker.connect()
    try:
        rows = {r["msg"]: r["text"] for r in chat.chat_rows(conn, iid)}
    finally:
        conn.close()
    assert rows == {names[0]: "줄1\n줄2\n", names[1]: "옛 맥\n줄"}


def test_issue_chat_card_rows_jump_to_room():
    r = dict(_row(1, 0), at=_at(0, "10:46:12"))
    card = chat.render_card("tok", 12, [r], [])
    hrefs = [_html.unescape(h) for h in re.findall(r'<a class="row" href="([^"]*)"', card)]
    assert len(hrefs) == 1
    u = urllib.parse.urlsplit(hrefs[0])
    assert u.path == "/assist/chat"
    # parse_qs 왕복이 at 의 `+09:00` 을 지키는지까지 잰다(인코딩이 빠지면 공백이 된다)
    assert urllib.parse.parse_qs(u.query) == {
        "space": ["spaces/A"], "label": ["시험 공간"], "issue": ["12"],
        "msg": ["spaces/A/messages/1"], "at": [_at(0, "10:46:12")]}
    assert 'href="/assist/chat?issue=12"' in card          # 채팅 화면 버튼은 그대로(주소만 비서 아래로, #2348 판 2)
